from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from bridge import Bridge, BridgeError, load_checker, write_object

TODAY = date(2026, 12, 9)
DUE = date(2026, 12, 10)
CONVERSATION = "00000000-0000-4000-8000-000000000001"
NEW_CONVERSATION = "00000000-0000-4000-8000-000000000002"


def turn(message, answer=None, truncated=False):
    items = [{"type": "userMessage", "content": [{"type": "text", "text": message}]}]
    if answer is not None:
        items.append({"type": "agentMessage", "text": answer, "truncated": truncated})
    return {"id": str(uuid.uuid4()), "status": "completed", "items": items}


class BridgeTest(unittest.TestCase):
    def setUp(self):
        working = tempfile.TemporaryDirectory()
        self.addCleanup(working.cleanup)
        self.root = Path(working.name)
        self.bridge = Bridge(self.root)
        self.checker = load_checker()
        self.ledger = self.checker.FILES[0]
        self.item = "BB-FIXTURE"
        self.path = self.root / self.ledger
        self.other = self.root / self.checker.FILES[1]
        for name in self.checker.FILES:
            self.write_ledger(name)
        self.bridge.bind(CONVERSATION)
        self.prepared = self.bridge.prepare(self.ledger, self.item, "缺少一个步骤", "解释状态变化")
        self.original = self.path.read_bytes()
        self.opening = turn(self.prepared["prompt"])

    def write_ledger(self, name):
        content = ["测试前序", self.checker.START,
                   "| " + " | ".join(self.checker.REQUIRED) + " |", "| " + " | ".join(["---"] * 11) + " |"]
        if name == self.checker.FILES[0]:
            content.append("| BB-FIXTURE | 事件循环 | 已讲 | 冷测未过 | 1 | 2026-12-08 | 待核 | 不适用 | BB-FIXTURE | 执行时机 | 原答记录 |")
        if name == "算法台账.md":
            content.append("| LC-FIXTURE | 遍历 | 未讲 | 待核 | - | 待核 | 待核 | 否 | LC-FIXTURE | 遍历顺序 | 旧记录 |")
        (self.root / name).write_text("\n".join(content + [self.checker.END, "", "测试历史"]) + "\n")

    def answer(self, **changes):
        payload = {"schema_version": 1, "task_id": self.prepared["task_id"],
                   "outcome": "assisted_pass", "retest_points": ["判断输出顺序"]}
        payload.update(changes)
        return "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"

    def transcript(self, *recent, include_opening=True, conversation=CONVERSATION):
        turns = [*recent, self.opening] if include_opening else list(recent)
        return {"thread": {"id": conversation, "kind": "chatgpt"}, "turns": turns}

    def reject(self, expected, transcript):
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.resume(transcript, TODAY, DUE)
        self.assertEqual(outcome.exception.code, expected)
        self.assertEqual(self.original, self.path.read_bytes())
        self.assertEqual(self.bridge.status()["phase"], "teaching")

    def test_native_resume_and_replay(self):
        native = self.transcript(turn("教学结束", self.answer()), turn("继续举例", "举例"))
        other_before = self.other.read_bytes()
        self.assertEqual(self.bridge.resume(native, TODAY, DUE)["status"], "resumed")
        row, = self.checker.read_table(self.path)
        self.assertEqual((row["原评分"], row["最近冷测"], row["复测日期"]), ("1", "2026-12-08", DUE.isoformat()))
        self.assertEqual(row["验收状态"], "辅导后通过，待独立复测")
        self.assertTrue(self.path.read_text().endswith("测试历史\n"))
        self.assertEqual(self.other.read_bytes(), other_before)
        imported = self.path.read_bytes()
        self.assertEqual(self.bridge.resume(native, TODAY, DUE)["status"], "already_imported")
        self.assertEqual(self.path.read_bytes(), imported)

    def test_pending_messages_leave_task_paused(self):
        self.reject("dispatch_not_visible", self.transcript(include_opening=False))
        self.reject("waiting_for_finish", self.transcript(turn("还需例子", "再举例")))
        self.reject("incomplete_result", self.transcript(turn("教学结束", self.answer(), truncated=True)))
        self.reject("incomplete_result", self.transcript(turn("教学结束", "{")))

    def test_reject_mismatches_and_no_independent_grades(self):
        self.reject("wrong_conversation", self.transcript(conversation=str(uuid.uuid4())))
        self.reject("wrong_task", self.transcript(turn("教学结束", self.answer(task_id="other"))))
        self.reject("invalid_result", self.transcript(turn("教学结束", self.answer(outcome="independent_pass"))))
        self.reject("invalid_result", self.transcript(turn("教学结束", self.answer(score=2))))

    def test_pause_survives_restart_and_incomplete_older_result_is_ignored(self):
        self.bridge = Bridge(self.root)
        old_end = turn("教学结束", self.answer(task_id="old"))
        native = self.transcript(turn("教学结束", self.answer()))
        native["turns"].append(old_end)
        self.assertEqual(self.bridge.resume(native, TODAY, DUE)["status"], "resumed")

    def test_recovery_after_ledger_commit_before_state_commit(self):
        paused = self.bridge.current()
        native = self.transcript(turn("教学结束", self.answer()))
        self.bridge.resume(native, TODAY, DUE)
        updated = self.path.read_bytes()
        write_object(self.bridge.state, paused)
        self.assertEqual(self.bridge.resume({}, TODAY, DUE)["status"], "resumed")
        self.assertEqual(self.path.read_bytes(), updated)

    def test_newer_independent_evidence_is_preserved(self):
        modified = self.path.read_text().replace("冷测未过 | 1", "冷测通过 | 2")
        self.path.write_text(modified)
        native = self.transcript(turn("教学结束", self.answer()))
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.resume(native, TODAY, DUE)
        self.assertEqual(outcome.exception.code, "ledger_changed")
        self.assertEqual(self.path.read_text(), modified)
        self.assertTrue(self.bridge.result_path(self.bridge.current()).exists())

    def test_algorithm_stays_unrated_and_enters_existing_queue(self):
        self.bridge.cancel(self.prepared["task_id"])
        self.prepared = self.bridge.prepare("算法台账.md", "LC-FIXTURE", "循环边界", "理解遍历")
        self.opening = turn(self.prepared["prompt"])
        native = self.transcript(turn("教学结束。", self.answer(outcome="unresolved")))
        self.bridge.resume(native, TODAY, DUE)
        row, = self.checker.read_table(self.root / "算法台账.md")
        self.assertEqual((row["原评分"], row["循环"], row["学习经历"]), ("-", "是", "已讲"))
        self.assertEqual(row["验收状态"], "尚未理解，待独立复测")
        self.assertEqual(self.checker.audit(self.root, TODAY)["errors"], [])

    def checkpoint_answer(self, **changes):
        point = {
            "schema_version": 1, "kind": "checkpoint", "task_id": self.prepared["task_id"],
            "segment_id": self.prepared["segment_id"], "current_point": "微任务何时执行",
            "covered": ["同步代码先执行"], "obstacles": ["调用栈清空的含义"],
            "latest_exercise": {"question": "输出是什么", "answer": "A C B，但理由说不清"},
            "remaining_practice": ["两个微任务怎么排"], "next_action": "用调用栈图展示最后一行退出",
            "student_state": "第一次输出答对，理由尚不清楚", "preferences": ["沿用 A/B/C 小例"],
        }
        point.update(changes)
        return json.dumps(point, ensure_ascii=False)

    def save_fixture_checkpoint(self):
        return self.bridge.checkpoint(self.transcript(turn("保存断点", self.checkpoint_answer())))

    def test_cross_chat_checkpoint_and_completion_preserve_identity(self):
        self.assertEqual(self.save_fixture_checkpoint()["status"], "checkpoint_saved")
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.bridge.checkpoint({})["status"], "checkpoint_already_saved")
        self.bridge = Bridge(self.root)
        reopened = self.bridge.continue_teaching(NEW_CONVERSATION, None)
        self.assertEqual(reopened["task_id"], self.prepared["task_id"])
        self.assertNotEqual(reopened["segment_id"], self.prepared["segment_id"])
        self.assertEqual(reopened["conversation_id"], NEW_CONVERSATION)
        self.assertIn("A C B，但理由说不清", reopened["prompt"])
        self.assertIn("用调用栈图展示最后一行退出", reopened["prompt"])
        self.assertNotIn("原答记录", reopened["prompt"])
        self.reject("wrong_conversation", self.transcript(turn("教学结束", self.answer())))
        self.opening = turn(reopened["prompt"])
        result = self.bridge.resume(
            self.transcript(turn("教学结束", self.answer()), conversation=NEW_CONVERSATION), TODAY, DUE
        )
        self.assertEqual(result["status"], "resumed")
        self.assertEqual(self.bridge.status()["assessment"], "pending_independent")

    def test_same_chat_ignores_previous_segment(self):
        stale_pause = turn("暂停教学", self.checkpoint_answer())
        native = self.transcript(stale_pause)
        self.assertEqual(self.bridge.resume(native, TODAY, DUE)["status"], "checkpoint_saved")
        reopened = self.bridge.continue_teaching(None, None)
        self.assertEqual(reopened["conversation_id"], CONVERSATION)
        self.reject("dispatch_not_visible", native)
        latest = self.transcript(turn(reopened["prompt"]), stale_pause)
        self.reject("waiting_for_finish", latest)
        self.opening = turn(reopened["prompt"])
        mismatched = self.transcript(turn("保存断点", self.checkpoint_answer()))
        self.reject("wrong_segment", mismatched)

    def test_pause_does_not_import_result_and_incomplete_checkpoint_keeps_teaching(self):
        self.reject("invalid_checkpoint", self.transcript(turn("保存断点", self.checkpoint_answer(covered=None))))
        self.reject("incomplete_result", self.transcript(turn("保存断点", self.checkpoint_answer(), truncated=True)))
        both = self.transcript(turn("教学结束", self.answer()), turn("保存断点", self.checkpoint_answer()))
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.checkpoint(both)
        self.assertEqual(outcome.exception.code, "lesson_finished")
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_can_park_one_topic_and_later_resume_it(self):
        first = self.prepared
        self.save_fixture_checkpoint()
        second = self.bridge.prepare("算法台账.md", "LC-FIXTURE", "新主题", "遍历", park_paused=True)
        self.assertEqual(self.bridge.status()["parked_tasks"][0]["task_id"], first["task_id"])
        self.bridge.cancel(second["task_id"])
        resumed = self.bridge.continue_teaching(NEW_CONVERSATION, first["task_id"])
        self.assertEqual(resumed["task_id"], first["task_id"])
        self.assertEqual(self.bridge.status()["parked_tasks"], [])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_interrupted_chat_can_use_explicit_last_checkpoint(self):
        self.save_fixture_checkpoint()
        reopened = self.bridge.continue_teaching(NEW_CONVERSATION, None)
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.continue_teaching(CONVERSATION, None)
        self.assertEqual(outcome.exception.code, "active_task")
        recovered = self.bridge.continue_teaching(CONVERSATION, None, from_last_checkpoint=True)
        self.assertNotEqual(recovered["segment_id"], reopened["segment_id"])
        self.assertIn("用调用栈图展示最后一行退出", recovered["prompt"])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_cross_account_recovery_from_local_checkpoint_only(self):
        self.save_fixture_checkpoint()
        self.assertEqual(self.bridge.switch_account()["status"], "account_switch_pending")
        self.bridge = Bridge(self.root)
        self.assertEqual(self.bridge.status()["account_state"], "awaiting_binding")
        self.assertIsNone(self.bridge.status()["conversation_id"])
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.continue_teaching(NEW_CONVERSATION, None)
        self.assertEqual(outcome.exception.code, "account_rebind_required")
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.rebind_account(CONVERSATION, {})
        self.assertEqual(outcome.exception.code, "retired_conversation")

        memory = {
            "tech_stack": ["Vue", "TypeScript"], "foundations": ["会写 Promise 基础例子"],
            "goals": ["独立解释技术原理"], "preferences": ["画图、一次一道题"],
            "continuity": ["下一学习块复测事件循环"], "project_guidance": ["复用现有计划"],
        }
        file = Path(self.bridge.export_recovery(memory)["path"])
        portable = file.read_text()
        self.assertNotIn(CONVERSATION, portable)
        self.assertNotIn("conversation_id", portable)
        self.assertNotIn("原答记录", portable)
        self.assertIn("A C B，但理由说不清", portable)
        self.assertIn("Vue", portable)
        self.assertEqual(self.path.read_bytes(), self.original)
        rebound = self.bridge.rebind_account(NEW_CONVERSATION, memory)
        self.assertEqual(rebound["task_id"], self.prepared["task_id"])
        self.assertNotEqual(rebound["segment_id"], self.prepared["segment_id"])
        self.assertEqual(rebound["conversation_id"], NEW_CONVERSATION)
        self.assertIn("用调用栈图展示最后一行退出", rebound["prompt"])
        self.assertIn("画图、一次一道题", rebound["prompt"])
        self.assertEqual(self.bridge.conversation(), NEW_CONVERSATION)
        self.reject("wrong_conversation", self.transcript(turn("教学结束", self.answer())))
        self.opening = turn(rebound["prompt"])
        resumed = self.bridge.resume(
            self.transcript(turn("教学结束", self.answer()), conversation=NEW_CONVERSATION), TODAY, DUE
        )
        self.assertEqual(resumed["status"], "resumed")
        row, = self.checker.read_table(self.path)
        self.assertEqual((row["原评分"], row["最近冷测"]), ("1", "2026-12-08"))
        self.assertEqual(self.bridge.status()["assessment"], "pending_independent")

    def test_account_switch_before_checkpoint_does_not_invent_progress(self):
        self.assertFalse(self.bridge.switch_account()["checkpoint_available"])
        rebound = self.bridge.rebind_account(NEW_CONVERSATION, {"preferences": ["每次问一题"]})
        self.assertTrue(rebound["teaching"])
        self.assertIn('"checkpoint": null', rebound["prompt"])
        self.assertIn("缺少一个步骤", rebound["prompt"])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_idle_account_restore_has_no_new_lesson_and_rejects_secrets_fields(self):
        self.bridge.cancel(self.prepared["task_id"])
        self.bridge.switch_account()
        with self.assertRaises(BridgeError) as outcome:
            self.bridge.export_recovery({"cookie": ["not allowed"]})
        self.assertEqual(outcome.exception.code, "invalid_memory")
        self.assertFalse((self.bridge.local / "recovery.json").exists())
        rebound = self.bridge.rebind_account(NEW_CONVERSATION, {"continuity": ["等工作区安排"]})
        self.assertFalse(rebound["teaching"])
        self.assertNotIn("LCB_TASK ", rebound["prompt"])
        self.assertIn('"lesson": null', rebound["prompt"])

    def test_cached_final_result_can_be_imported_without_old_account(self):
        saved = json.loads(self.answer().removeprefix("```json\n").removesuffix("\n```"))
        saved.update(conversation_id=CONVERSATION, turn_id=str(uuid.uuid4()))
        write_object(self.bridge.result_path(self.bridge.current()), saved)
        self.bridge.switch_account()
        rebound = self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.assertTrue(rebound["pending_result"])
        exported = json.loads(Path(self.bridge.export_recovery({})["path"]).read_text())
        self.assertIsNone(exported["lesson"])
        self.assertFalse(rebound["teaching"])
        self.assertIn('"lesson": null', rebound["prompt"])
        self.assertEqual(self.bridge.resume({}, TODAY, DUE)["status"], "resumed")

    def test_parked_task_loses_old_binding_and_uses_new_default(self):
        first = self.prepared
        self.save_fixture_checkpoint()
        second = self.bridge.prepare("算法台账.md", "LC-FIXTURE", "新主题", "遍历", park_paused=True)
        self.bridge.switch_account()
        self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.bridge.cancel(second["task_id"])
        resumed = self.bridge.continue_teaching(None, first["task_id"])
        self.assertEqual(resumed["conversation_id"], NEW_CONVERSATION)
        self.assertEqual(resumed["task_id"], first["task_id"])


    def batch_fixture(self):
        self.bridge.cancel(self.prepared["task_id"])
        line = next(l for l in self.path.read_text().splitlines() if l.startswith("| BB-"))
        self.ids = [f"BB-{n}" for n in range(9)]
        self.path.write_text(self.path.read_text().replace(line, "\n".join(
            line.replace(self.item, key).replace("事件循环", f"问题{key}") for key in self.ids)))
        self.original = self.path.read_bytes()
        self.batch = {"items": [{"item_id": key, "answer": "原答片段", "gap": "机制缺口"} for key in self.ids]}
        self.prepared = self.bridge.prepare(self.ledger, "", "", "集中补讲", batch=self.batch)
        self.opening = turn(self.prepared["prompt"])
        self.report = json.loads(self.prepared["prompt"].splitlines()[-1])
        for result in self.report["items"][:6]:
            result.update(outcome="explained", retest_points=["再问原因"])

    def batch_transcript(self):
        return self.transcript(turn("教学结束", json.dumps(self.report)), turn("我用输入下标保存结果"))

    def test_six_of_nine_then_different_lesson(self):
        self.batch_fixture()
        self.report["items"][0].update(outcome="assisted_pass", quote="输入下标")
        before = self.checker.read_table(self.path)
        receipt = self.bridge.resume(self.batch_transcript(), TODAY, DUE)
        self.assertEqual(list(receipt["next_review"]), self.ids[:6])
        after = self.checker.read_table(self.path)
        self.assertEqual(before[6:], after[6:])
        self.assertTrue(all(row["原评分"] == "1" for row in after))
        self.assertEqual(after[0]["验收状态"], "辅导后通过，待独立复测")
        self.assertEqual(self.bridge.resume({}, TODAY, DUE)["status"], "already_imported")
        self.assertEqual(self.path.read_text().count("LCB:"), 6)
        self.bridge.prepare("算法台账.md", "LC-FIXTURE", "背景", "目标")
        self.assertEqual([q["item_id"] for q in Bridge(self.root).status()["pending"]], self.ids[6:])

    def test_batch_rejects_wrong_ids_and_absent_answer(self):
        self.batch_fixture()
        items = self.report["items"]
        self.report["items"] = items[:-1]
        self.reject("invalid_result", self.batch_transcript())
        self.report["items"] = items[::-1]
        self.reject("invalid_result", self.batch_transcript())
        self.report["items"] = items
        items[0].update(outcome="assisted_pass", quote="原答片段")
        self.reject("missing_evidence", self.batch_transcript())
        self.assertFalse(self.bridge.result_path(self.prepared).exists())

    def test_batch_late_conflict_keeps_earlier_rows_unchanged(self):
        self.batch_fixture()
        self.path.write_text(self.path.read_text().replace("问题BB-5", "其他题"))
        self.original = self.path.read_bytes()
        self.reject("ledger_changed", self.batch_transcript())
        self.assertTrue(self.bridge.result_path(self.prepared).exists())

    def test_batch_pause_switch_and_stale_segment(self):
        self.batch_fixture()
        self.save_fixture_checkpoint()
        self.bridge.switch_account()
        rebound = self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.assertIn("问题BB-8", rebound["prompt"])
        self.assertNotIn("原答记录", rebound["prompt"])
        self.opening = turn(rebound["prompt"])
        def resume():
            transcript = self.batch_transcript()
            transcript["thread"]["id"] = NEW_CONVERSATION
            return self.bridge.resume(transcript, TODAY, DUE)
        with self.assertRaisesRegex(BridgeError, "分段"):
            resume()
        self.report["segment_id"] = rebound["segment_id"]
        self.assertEqual(len(resume()["pending"]), 3)

    def test_batch_parked_overlap_and_duplicate_input(self):
        self.batch_fixture()
        self.save_fixture_checkpoint()
        with self.assertRaisesRegex(BridgeError, "已有断点"):
            self.bridge.prepare(self.ledger, self.ids[-1], "", "", True)
        self.batch["items"][1] = self.batch["items"][0]
        with self.assertRaisesRegex(BridgeError, "重复"):
            self.bridge.prepare(self.ledger, "", "", "", True, self.batch)

    def test_batch_none_started_and_unresolved(self):
        self.batch_fixture()
        self.report = json.loads(self.prepared["prompt"].splitlines()[-1])
        self.report["items"][0].update(outcome="unresolved", retest_points=["前置知识"])
        receipt = self.bridge.resume(self.batch_transcript(), TODAY, DUE)
        self.assertEqual(len(receipt["pending"]), 9)
        self.assertEqual(len(receipt["next_review"]), 1)
        self.prepared = self.bridge.prepare(self.ledger, self.ids[0], "", "补讲")
        self.opening = turn(self.prepared["prompt"])
        self.bridge.resume(self.transcript(turn("教学结束", self.answer())), TODAY, DUE)
        self.assertEqual(len(self.bridge.status()["pending"]), 8)


    def test_multiple_switches_do_not_reuse_retired_routes(self):
        self.bridge.switch_account()
        self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.bridge.switch_account()
        self.bridge.switch_account()
        for old in (CONVERSATION, NEW_CONVERSATION):
            with self.assertRaisesRegex(BridgeError, "已解绑"):
                self.bridge.rebind_account(old, {})
        target = str(uuid.uuid4())
        self.bridge.rebind_account(target, {})
        self.assertEqual(Bridge(self.root).status()["bound_conversation_id"], target)

    def test_pending_ids_after_switch_without_reopening_old_lesson(self):
        self.batch_fixture()
        self.bridge.resume(self.batch_transcript(), TODAY, DUE)
        self.bridge.switch_account()
        receipt = self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.assertFalse(receipt["teaching"])
        self.assertNotIn(CONVERSATION, receipt["prompt"])
        self.assertNotIn("原答片段", receipt["prompt"])
        self.assertNotIn(self.ids[0], receipt["prompt"])
        for key in self.ids[6:]:
            self.assertIn(key, receipt["prompt"])
        self.assertEqual(self.bridge.status()["bound_conversation_id"], NEW_CONVERSATION)

    def test_changed_secondary_row_blocks_account_recovery(self):
        self.batch_fixture()
        self.bridge.switch_account()
        self.path.write_text(self.path.read_text().replace("问题BB-8", "其他题"))
        with self.assertRaisesRegex(BridgeError, "记录已变化"):
            self.bridge.rebind_account(NEW_CONVERSATION, {})
        self.assertEqual(self.bridge.status()["account_state"], "awaiting_binding")
        self.assertFalse((self.bridge.local / "recovery.json").exists())

    def test_unstarted_batch_preserves_file(self):
        self.batch_fixture()
        self.report = json.loads(self.prepared["prompt"].splitlines()[-1])
        receipt = self.bridge.resume(self.batch_transcript(), TODAY, DUE)
        self.assertEqual(receipt["next_review"], {})
        self.assertEqual(len(receipt["pending"]), 9)
        self.assertEqual(self.original, self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
