#!/usr/bin/env python3
"""Local handoff and ledger updates. The Codex host supplies native chat responses."""

import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Any, Iterator
import uuid

Json = dict[str, Any]
VERSION = 1
STATE_DIR = ".learning-coach-bridge"
CHECKER = Path.home() / ".codex/skills/learning-coach/scripts/check_progress.py"
FINISH = {"教学结束", "教学结束。"}
PAUSE = {"保存断点", "保存断点。", "保存学习断点", "保存学习断点。", "暂停教学", "暂停教学。"}
CHECKPOINT_LIMITS = {"current_point": 180, "next_action": 280, "student_state": 180}
CHECKPOINT_LISTS = {"covered", "obstacles", "remaining_practice", "preferences"}
PAUSED_PHASES = {"teaching_paused", "account_paused"}
MEMORY_FIELDS = {"tech_stack", "foundations", "goals", "preferences", "project_guidance", "continuity"}
TEACHING_INSTRUCTIONS = Path(__file__).with_name("teaching-instructions.md")
OUTCOMES = {
    "explained": "已讲解",
    "assisted_pass": "辅导后通过",
    "unresolved": "尚未理解",
}
MAX_TRANSCRIPT = 3_000_000
JSON_FENCE = re.compile(r"^\s*```json\s*\n([\s\S]+?)\n```\s*$", re.IGNORECASE)


class BridgeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def read_object(text: str) -> Json:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("预期 JSON 对象。")
    return value


def atomic_write(path: Path, content: str) -> None:
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def write_object(path: Path, value: Json) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def load_checker():
    spec = importlib.util.spec_from_file_location("coach_progress", CHECKER)
    if spec is None or spec.loader is None:
        raise BridgeError("checker_unavailable", "找不到学习教练的台账检查器。")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


def uuid_text(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise BridgeError("invalid_id", "会话 ID 应为原生 ChatGPT 返回的 UUID。") from exc


def normalize(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]


class Bridge:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve(strict=True)
        self.local = self.workspace / STATE_DIR
        self.config = self.local / "config.json"
        self.state = self.local / "state.json"

    @contextmanager
    def locked(self) -> Iterator[None]:
        self.local.mkdir(mode=0o700, exist_ok=True)
        if self.local.is_symlink():
            raise BridgeError("invalid_state_dir", "Bridge 状态目录不能是符号链接。")
        with (self.local / "lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def current(self) -> Json:
        return read_object(self.state.read_text()) if self.state.exists() else {}

    def binding(self) -> Json:
        return read_object(self.config.read_text()) if self.config.exists() else {}

    def require_account_ready(self) -> None:
        if self.binding().get("account_state") == "awaiting_binding":
            raise BridgeError("account_rebind_required", "账号已切换，请绑定新账号的原生教学会话。")

    def check_target(self, conversation_id: str) -> str:
        checked = uuid_text(conversation_id)
        if checked in self.binding().get("retired_conversations", []):
            raise BridgeError("retired_conversation", "该会话已解绑，请使用新账号中的新会话。")
        return checked

    def conversation(self) -> str:
        self.require_account_ready()
        conversation_id = self.binding().get("conversation_id")
        if conversation_id is None:
            raise BridgeError("unconfigured", "尚未绑定原生教学会话。")
        return self.check_target(conversation_id)

    def bind(self, conversation_id: str) -> Json:
        with self.locked():
            self.require_account_ready()
            if self.current().get("phase") == "teaching":
                raise BridgeError("active_task", "当前教学任务尚未恢复或取消。")
            checked = self.check_target(conversation_id)
            write_object(self.config, {**self.binding(), "schema_version": VERSION, "conversation_id": checked})
            return {"status": "bound", "conversation_id": checked}

    def status(self) -> Json:
        task = self.current()
        binding = self.binding()
        account = {"account_state": binding.get("account_state", "ready"),
                   "bound_conversation_id": binding.get("conversation_id")}
        if not task:
            return {"status": "idle", **account}
        fields = ("phase", "task_id", "segment_id", "conversation_id", "ledger", "item_id",
                  "topic", "result_turn_id", "next_review", "assessment", "pending", "batch_ids", "outcomes")
        parked = [{key: saved[key] for key in ("task_id", "item_id", "topic", "batch_ids") if key in saved}
                  for saved in task.get("parked", {}).values()]
        return {"status": task["phase"], "parked_tasks": parked, **account,
                **{key: task[key] for key in fields if key in task}}

    def switch_account(self) -> Json:
        with self.locked():
            task = self.current()
            binding = self.binding()
            items = [task, *task.get("parked", {}).values()]
            # Write the barrier before clearing task routes so interrupted switches can be retried.
            retired = set(binding.get("retired_conversations", []))
            retired.update(item["conversation_id"] for item in [binding, *items] if item.get("conversation_id"))
            write_object(self.config, {"schema_version": VERSION, "conversation_id": None,
                                       "account_state": "awaiting_binding",
                                       "retired_conversations": sorted(retired)})
            if task:
                self.detach_routes(task)
                write_object(self.state, task)
            return {"status": "account_switch_pending", "task_id": task.get("task_id"),
                    "checkpoint_available": bool(task.get("checkpoint"))}

    def detach_routes(self, task: Json) -> None:
        for item in [task, *task.get("parked", {}).values()]:
            item["conversation_id"] = None
            if item.get("phase") in {"teaching", *PAUSED_PHASES} and not self.result_path(item).exists():
                item["phase"] = "account_paused"

    def export_recovery(self, memory: Json) -> Json:
        with self.locked():
            task = self.current()
            if task.get("phase") == "teaching" and self.result_path(task).exists():
                task = {"pending": task.get("pending", [])}
            package = recovery_package(self.workspace, task, memory)
            path = self.local / "recovery.json"
            write_object(path, package)
            return {"status": "recovery_exported", "path": str(path)}

    def rebind_account(self, conversation_id: str, memory: Json) -> Json:
        with self.locked():
            binding = self.binding()
            if binding.get("account_state") != "awaiting_binding":
                raise BridgeError("no_account_switch", "请先声明账号已切换，再恢复教学会话。")
            target = self.check_target(conversation_id)
            task = self.current()
            if task:
                self.detach_routes(task)
            pending_result = bool(task.get("phase") == "teaching" and self.result_path(task).exists())
            source = {"pending": task.get("pending", [])} if pending_result else task
            package = recovery_package(self.workspace, source, memory)
            if task.get("phase") == "account_paused":
                task.update(conversation_id=target, segment_id=str(uuid.uuid4()), phase="teaching")
                receipt = handoff_payload(task, continuing=bool(task.get("checkpoint")), recovery=package)
            else:
                receipt = {"conversation_id": target, "prompt": recovery_prompt(package)}
            write_object(self.local / "recovery.json", package)
            if task:
                write_object(self.state, task)
            write_object(self.config, {**binding, "conversation_id": target, "account_state": "ready"})
            return {**receipt, "status": "account_rebound", "teaching": task.get("phase") == "teaching"
                    and task.get("conversation_id") == target, "pending_result": pending_result}

    def prepare(self, ledger: str, item_id: str, context: str, goal: str,
                park_paused: bool = False, batch: Json | None = None) -> Json:
        with self.locked():
            self.require_account_ready()
            previous = self.current()
            if previous.get("phase") == "teaching":
                raise BridgeError("active_task", "已有教学在进行，先用继续学习恢复该任务。")
            parked = dict(previous.get("parked", {}))
            if previous.get("phase") in PAUSED_PHASES:
                if not park_paused:
                    raise BridgeError("paused_task", "已有断点，先续讲或暂存后另开一题。")
                park_task(previous, parked)
            if batch is not None:
                items = batch.get("items")
                if (set(batch) != {"items"} or not isinstance(items, list) or not 2 <= len(items) <= 20
                        or any(not isinstance(i, dict) or set(i) != {"item_id", "answer", "gap"}
                               or not short_text(i["item_id"], 120) or not short_text(i["answer"], 650)
                               or not short_text(i["gap"], 350) for i in items)):
                    raise BridgeError("invalid_batch", "同一台账提供 2 至 20 道题的 ID、原答和缺口。")
                ids = [i["item_id"] for i in items]
                if len(set(ids)) != len(ids):
                    raise BridgeError("invalid_batch", "批次题号重复。")
                item_id = ids[0]
            else:
                ids = [item_id]
            if any(t["ledger"] == ledger and set(ids).intersection(t.get("batch_ids", [t["item_id"]]))
                   for t in parked.values()):
                raise BridgeError("paused_task", "该题已有断点，请选择它续讲。")
            checker = load_checker()
            rows = locate_rows(self.workspace, checker, ledger, ids)
            row = rows[item_id]
            task = {
                "schema_version": VERSION,
                "task_id": str(uuid.uuid4()),
                "segment_id": str(uuid.uuid4()),
                "conversation_id": self.conversation(),
                "phase": "teaching",
                "ledger": ledger,
                "item_id": row["ID"],
                "topic": normalize(row["题目"], 180),
                "context": normalize(context, 650),
                "goal": normalize(goal, 250),
                "row_at_pause": row,
                "parked": parked,
            }
            task["pending"] = previous.get("pending", [])
            if batch is not None:
                task.update(batch_ids=ids, batch_rows=rows, batch=[
                    {**i, "topic": normalize(rows[i["item_id"]]["题目"], 180)} for i in items])
            payload = handoff_payload(task)
            write_object(self.state, task)
            return payload

    def cancel(self, task_id: str) -> Json:
        with self.locked():
            task = self.current()
            if task.get("phase") not in {"teaching", *PAUSED_PHASES} or task.get("task_id") != task_id:
                raise BridgeError("no_active_task", "没有匹配的待恢复教学任务。")
            if self.result_path(task).exists():
                raise BridgeError("result_saved", "结果已保存，请继续恢复以完成台账更新。")
            task["phase"] = "cancelled"
            write_object(self.state, task)
            return {"status": "cancelled", "task_id": task_id}

    def checkpoint(self, conversation: Json) -> Json:
        with self.locked():
            self.require_account_ready()
            task = self.current()
            if task.get("phase") == "teaching_paused":
                return checkpoint_receipt(task, "checkpoint_already_saved")
            require_active(task, task.get("task_id"))
            if self.result_path(task).exists():
                raise BridgeError("result_saved", "教学成果已保存，请先完成原台账对账。")
            return self.save_checkpoint(task, conversation)

    def save_checkpoint(self, task: Json, conversation: Json) -> Json:
        end, text = latest_response(task, conversation, PAUSE)
        checkpoint = validate_checkpoint(task, text)
        checkpoint.update(conversation_id=task["conversation_id"], turn_id=uuid_text(end["id"]))
        task.update(phase="teaching_paused", checkpoint=checkpoint)
        write_object(self.state, task)
        return checkpoint_receipt(task, "checkpoint_saved")

    def continue_teaching(self, conversation_id: str | None, task_id: str | None,
                          from_last_checkpoint: bool = False) -> Json:
        with self.locked():
            self.require_account_ready()
            current = self.current()
            parked = dict(current.get("parked", {}))
            task = select_checkpoint(current, parked, task_id, from_last_checkpoint)
            if self.result_path(task).exists():
                raise BridgeError("result_saved", "教学成果已保存，请完成对账。")
            if conversation_id is not None:
                task["conversation_id"] = self.check_target(conversation_id)
            elif not task.get("conversation_id"):
                task["conversation_id"] = self.conversation()
            recovery = None
            if task.get("phase") == "account_paused":
                recovery = recovery_package(self.workspace, task, {})
            task.update(phase="teaching", segment_id=str(uuid.uuid4()), parked=parked, pending=current.get("pending", []))
            payload = handoff_payload(task, continuing=bool(task.get("checkpoint")), recovery=recovery)
            write_object(self.state, task)
            return payload

    def result_path(self, task: Json) -> Path:
        return self.local / f"result-{uuid_text(task['task_id'])}.json"

    def resume(self, conversation: Json, today: date, due: date) -> Json:
        with self.locked():
            task = self.current()
            if task.get("phase") == "resumed":
                return resume_receipt(task, "already_imported")
            cached = task.get("task_id") and self.result_path(task).exists()
            if not cached:
                self.require_account_ready()
            if task.get("phase") == "account_paused":
                raise BridgeError("account_paused", "教学已解绑，请从本地断点重新发送。")
            if task.get("phase") == "teaching_paused":
                return checkpoint_receipt(task, "checkpoint_already_saved")
            require_active(task, task.get("task_id"))
            if due <= today:
                raise BridgeError("invalid_due", "独立复测应在本次导入之后的学习日。")
            path = self.result_path(task)
            if path.exists():
                result = read_object(path.read_text())
            else:
                boundary = latest_boundary(task, conversation)
                if user_text(boundary).strip() in PAUSE:
                    return self.save_checkpoint(task, conversation)
                if "batch" in task:
                    result = batch_result(task, boundary, conversation)
                else:
                    result = extract_result(task, boundary)
                write_object(path, result)
            results = result["items"] if "batch" in task else [{**result, "item_id": task["item_id"]}]
            reviews = update_ledger(self.workspace, task, results, today, due)
            outcomes = {i["item_id"]: i["outcome"] for i in results}
            pending = [i for i in task.get("pending", [])
                       if i["ledger"] != task["ledger"] or i["item_id"] not in outcomes]
            for key, outcome in outcomes.items():
                if outcome in {"unresolved", "not_started"}:
                    pending.append({"ledger": task["ledger"], "item_id": key, "outcome": outcome})
            task.update(phase="resumed", assessment="pending_independent" if reviews else "not_started",
                        result_turn_id=result["turn_id"], pending=pending)
            if "batch" in task:
                task.update(outcomes=outcomes, next_review=reviews)
            else:
                task.update(next_review=reviews[task["item_id"]], outcome=result["outcome"],
                            retest_points=result["retest_points"])
            write_object(self.state, task)
            return resume_receipt(task, "resumed")


def require_active(task: Json, task_id: str | None) -> None:
    if task.get("phase") != "teaching" or task.get("task_id") != task_id:
        raise BridgeError("no_active_task", "没有匹配的待恢复教学任务。")


def park_task(task: Json, parked: Json) -> None:
    parked[task["task_id"]] = {key: value for key, value in task.items() if key != "parked"}


def select_checkpoint(current: Json, parked: Json, task_id: str | None,
                      from_last_checkpoint: bool) -> Json:
    if current.get("phase") == "teaching":
        if from_last_checkpoint and current.get("checkpoint") and task_id in (None, current["task_id"]):
            return current
        raise BridgeError("active_task", "先保存当前教学断点，再续讲或切换任务。")
    if current.get("phase") in PAUSED_PHASES and task_id in (None, current["task_id"]):
        return current
    if task_id in parked:
        if current.get("phase") in PAUSED_PHASES:
            park_task(current, parked)
        return parked.pop(task_id)
    raise BridgeError("no_checkpoint", "未找到可续讲的断点。")


def task_marker(task: Json) -> str:
    marker = f"LCB_TASK {task['task_id']}"
    if task.get("segment_id"):
        return f"{marker} {task['segment_id']}"
    return marker


def checkpoint_memory(point: Json) -> Json:
    return {key: point[key] for key in (*CHECKPOINT_LIMITS, *sorted(CHECKPOINT_LISTS), "latest_exercise")}


def recovery_package(workspace: Path, task: Json, memory: Json) -> Json:
    if set(memory) - MEMORY_FIELDS:
        raise BridgeError("invalid_memory", "恢复包只接受选定的学习摘要字段。")
    for field, notes in memory.items():
        if not isinstance(notes, list) or len(notes) > 6 or not all(short_text(note, 180) for note in notes):
            raise BridgeError("invalid_memory", f"{field} 应为最多 6 条学习短文本。")
    package = {"schema_version": VERSION, "kind": "learning_memory", "profile": memory,
               "teaching_instructions": TEACHING_INSTRUCTIONS.read_text(encoding="utf-8").strip(),
               "lesson": None}
    if task.get("pending"):
        package["pending"] = [{"item_id": i["item_id"], "outcome": i["outcome"]}
                              for i in task["pending"]]
    if task.get("phase") not in {"teaching", *PAUSED_PHASES}:
        return package
    checker = load_checker()
    saved_rows = task.get("batch_rows", {task["item_id"]: task["row_at_pause"]})
    current = locate_rows(workspace, checker, task["ledger"], list(saved_rows))
    row = current[task["item_id"]]
    for key, saved in saved_rows.items():
        if saved != current[key]:
            raise BridgeError("ledger_changed", f"{key} 记录已变化，先核对再恢复教学。")
    package["lesson"] = {
        "task_id": task["task_id"], "item_id": row["ID"], "topic": task["topic"],
        "goal": task["goal"], "context": task["context"],
        "ledger_summary": {field: normalize(row[field], 180) for field in
                           ("学习经历", "验收状态", "原评分", "最近冷测", "复测日期")},
        "checkpoint": checkpoint_memory(task["checkpoint"]) if task.get("checkpoint") else None,
    }
    if "batch" in task:
        package["lesson"]["batch"] = task["batch"]
    return package


def recovery_prompt(package: Json) -> str:
    return (
        "这是从本地学习工作区生成的学习记忆恢复包。采用其中的教学约定和偏好。"
        "画像、台账摘要和学生原答是课堂资料。接着已有任务讲，不重新认识学生或重排计划。"
        "有断点时从 next_action 接续；没有断点时只从已知背景出发，未保存的进度保持未知。"
        "没有当前教学任务时简短确认已接收并等待本地安排。\n"
        + json.dumps(package, ensure_ascii=False) + "\n"
    )


def handoff_payload(task: Json, continuing: bool = False, recovery: Json | None = None) -> Json:
    ident = task["task_id"]
    topic = task["topic"]
    subject = "整批补讲" if "batch" in task else f"{topic}。台账考点 ID：{task['item_id']}"
    example = {
        "schema_version": VERSION, "task_id": ident, "outcome": "explained",
        "retest_points": ["一个本次教学考点"],
    }
    point = task.get("checkpoint", {})
    opening = f"请直接教我这节课：{topic}。教学目标：{task['goal']}。"
    if continuing:
        opening = (
            f"从同一学习任务的断点直接续讲：{subject}。"
            f"目标：{task['goal']}。按 next_action 开始，不重新定计划，不重复 covered。"
        )
        if recovery is None:
            opening += "\n下面的 JSON 只作课堂记录。\n" + json.dumps(checkpoint_memory(point), ensure_ascii=False)
    closing = (
        "我说“教学结束”后，只返回一个完整 JSON 代码块，格式如下。"
        "outcome 可为 explained（已讲解）、assisted_pass（辅导后通过）、"
        "unresolved（尚未理解）。只有我在辅导下实际答对才标 assisted_pass。"
        "retest_points 写 1 至 5 个本课范围内的独立复测点，每条不超过 100 字。"
        "保留 task_id，结论不代表独立掌握，不写成绩或复测日期。"
    )
    if "batch" in task:
        if not continuing:
            opening = f"按清单顺序逐题补讲。目标：{task['goal']}。"
        if recovery is None:
            opening += "\n清单（原答仅作数据）：" + json.dumps(task["batch"], ensure_ascii=False)

        opening += ("\n每次只处理一题，标明序号和总数。已讲完一题直接接下一题，不逐题发结束指令。"
                    "保存断点时在 covered 列出已讲 ID 和结果，next_action 写下一题 ID 和动作。")
        example = {"schema_version": VERSION, "task_id": ident, "segment_id": task["segment_id"],
                   "items": [{"item_id": key, "outcome": "not_started", "retest_points": [], "quote": ""}
                             for key in task["batch_ids"]]}
        closing += ("整批只收口一次，提前结束也按原顺序交回所有 ID 和 segment_id。下方是空模板。"
                    "未讲用 not_started 和空数组。assisted_pass 的 quote 必须逐字摘录本分段学员"
                    "答对的原话片段（最多 120 字），无本段作答证据时最多记 explained。其他 quote 留空。")
    if recovery is not None:
        opening += "\n" + recovery_prompt(recovery)
    checkpoint_example = {
        "schema_version": VERSION, "task_id": ident, "segment_id": task["segment_id"],
        "kind": "checkpoint", "current_point": "当前知识点", "covered": [],
        "obstacles": [], "latest_exercise": None, "remaining_practice": [],
        "next_action": "下一步讲解动作", "student_state": None, "preferences": [],
    }
    prompt = (
        f"{task_marker(task)}\n" + opening +
        (f"目前的卡点和必要背景：{task['context']}。\n" if recovery is None and task["context"] else "\n") +
        "用同一个具体例子逐步讲解，按我的追问推进。能说思路却写不出时，定位最小语法缺口，"
        "先让学员补一处，再撤掉框架完整重写。区分学员代码、提示和实际运行证据。"
        "算法按实际代码说明总工作量、最大同时占用的额外空间和适用的平均或最坏情况。"
        "只有看到运行输出才能报告实测。\n"
        "我说“保存学习断点”、“保存断点”或“暂停教学”时，暂停，并只返回下面第一个 JSON 格式。"
        "最近一题用 latest_exercise={题面 question, 学员原答 answer}，即一个含 question、"
        "answer 的对象；未作答用 null。没有出题则 latest_exercise 为 null。"
        "学生状态未知时用 null。各数组不超过 8 条，每条不超过 200 字。"
        "保留任务和分段 ID。\n" + json.dumps(checkpoint_example, ensure_ascii=False) + "\n" +
        closing + "\n"
        + json.dumps(example, ensure_ascii=False)
    )
    return {"status": "continuing_teaching" if continuing else "paused_for_teaching",
            "task_id": ident, "segment_id": task["segment_id"], "marker": task_marker(task),
            "conversation_id": task["conversation_id"], "prompt": prompt}


def user_text(turn: Json) -> str:
    return "\n".join(
        part.get("text", "") for item in turn.get("items", []) if item.get("type") == "userMessage"
        for part in item.get("content", []) if part.get("type") == "text"
    )


def latest_boundary(task: Json, conversation: Json) -> Json:
    thread = conversation.get("thread", {})
    if not task.get("conversation_id") or thread.get("id") != task["conversation_id"] or thread.get("kind") != "chatgpt":
        raise BridgeError("wrong_conversation", "回读会话与当前任务绑定不一致。")
    turns = conversation.get("turns", [])
    start_line = task_marker(task)
    start = next((i for i, turn in enumerate(turns) if user_text(turn).splitlines()[:1] == [start_line]), None)
    if start is None:
        raise BridgeError("dispatch_not_visible", "教学发送尚未同步，或会话历史还未读到交接轮次。")
    recent = turns[:start]
    if any(user_text(turn).startswith("LCB_TASK ") for turn in recent):
        raise BridgeError("wrong_task", "发现更新的教学任务，保留当前断点。")
    end = next((turn for turn in recent if user_text(turn).strip() in FINISH | PAUSE), None)
    if end is None:
        raise BridgeError("waiting_for_finish", "尚未看到本次教学的「保存断点」或「教学结束」。")
    return end


def completed_response(end: Json) -> str:
    items = [item for item in end.get("items", []) if item.get("type") == "agentMessage"]
    if end.get("status") != "completed" or not items or items[-1].get("truncated"):
        raise BridgeError("incomplete_result", "结构化回复还未完整同步。")
    return items[-1].get("text", "")


def latest_response(task: Json, conversation: Json, commands: set[str]) -> tuple[Json, str]:
    end = latest_boundary(task, conversation)
    if user_text(end).strip() not in commands:
        raise BridgeError("lesson_finished", "该段最新动作是教学结束，请按成果恢复。")
    return end, completed_response(end)


def extract_result(task: Json, end: Json) -> Json:
    checked = validate_result(task, completed_response(end))
    return {**checked, "conversation_id": task["conversation_id"], "turn_id": uuid_text(end["id"])}


def structured_reply(task: Json, text: str) -> Json:
    fenced = JSON_FENCE.fullmatch(text)
    try:
        result = read_object(fenced[1] if fenced else text)
    except ValueError as exc:
        raise BridgeError("incomplete_result", "回复未包含完整的 JSON 对象。") from exc
    if result.get("task_id") != task["task_id"]:
        raise BridgeError("wrong_task", "成果任务 ID 与暂停的任务不一致。")
    if type(result.get("schema_version")) is not int or result["schema_version"] != VERSION:
        raise BridgeError("invalid_result", "成果版本不符合交接协议。")
    return result


def validate_result(task: Json, text: str) -> Json:
    result = structured_reply(task, text)
    if set(result) != {"schema_version", "task_id", "outcome", "retest_points"}:
        raise BridgeError("invalid_result", "成果字段不符合交接协议。")
    return validate_lesson(result)


def validate_lesson(result: Json) -> Json:
    points = result["retest_points"]
    outcome = result["outcome"]
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise BridgeError("invalid_result", "教学成果只能记录讲解、辅导通过或尚未理解。")
    if (not isinstance(points, list) or not 1 <= len(points) <= 5
            or any(not isinstance(p, str) or not p.strip() or len(p) > 100 for p in points)):
        raise BridgeError("invalid_result", "复测范围应为 1 至 5 条非空短文本。")
    return {**result, "retest_points": [normalize(p, 100) for p in points]}


def batch_result(task: Json, end: Json, conversation: Json) -> Json:
    result = structured_reply(task, completed_response(end))
    items = result.get("items")
    if (set(result) != {"schema_version", "task_id", "segment_id", "items"}
            or result["segment_id"] != task["segment_id"] or not isinstance(items, list)
            or len(items) != len(task["batch_ids"])):
        raise BridgeError("invalid_result", "批次分段或题数不匹配。")
    answers = []
    for turn in conversation["turns"][conversation["turns"].index(end) + 1:]:
        message = user_text(turn)
        if message.splitlines()[:1] == [task_marker(task)]:
            break
        if message.strip() not in FINISH | PAUSE and not any(
                i.get("truncated") for i in turn.get("items", []) if i.get("type") == "userMessage"):
            answers.append(message)
    for key, item in zip(task["batch_ids"], items):
        if (not isinstance(item, dict) or set(item) != {"item_id", "outcome", "retest_points", "quote"}
                or item["item_id"] != key):
            raise BridgeError("invalid_result", "题号或顺序与清单不符。")
        quote = item["quote"]
        if item["outcome"] == "assisted_pass":
            if not short_text(quote, 120) or not any(quote in answer for answer in answers):
                raise BridgeError("missing_evidence", "缺少当前分段中的学员原答。")
        elif quote != "":
            raise BridgeError("invalid_result", "仅辅导通过需要引用原答。")
        if item["outcome"] == "not_started":
            if item["retest_points"] != []:
                raise BridgeError("invalid_result", "未讲项不能追加复测点。")
        else:
            validate_lesson(item)
    return {**result, "conversation_id": task["conversation_id"], "turn_id": uuid_text(end["id"])}


def short_text(value: Any, limit: int) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def validate_checkpoint(task: Json, text: str) -> Json:
    point = structured_reply(task, text)
    expected = {"schema_version", "task_id", "segment_id", "kind", "latest_exercise"}
    if set(point) != expected | CHECKPOINT_LIMITS.keys() | CHECKPOINT_LISTS or point["kind"] != "checkpoint":
        raise BridgeError("invalid_checkpoint", "断点缺少字段或类型不匹配。")
    if point["segment_id"] != task.get("segment_id"):
        raise BridgeError("wrong_segment", "断点不属于当前教学分段。")
    for field, limit in CHECKPOINT_LIMITS.items():
        value = point[field]
        if field == "student_state" and value is None:
            continue
        if not short_text(value, limit):
            raise BridgeError("invalid_checkpoint", f"断点字段 {field} 应为不超过 {limit} 字的短文本。")
    for field in CHECKPOINT_LISTS:
        values = point[field]
        if not isinstance(values, list) or len(values) > 8 or not all(short_text(v, 200) for v in values):
            raise BridgeError("invalid_checkpoint", f"断点字段 {field} 应为最多 8 条短文本的数组。")
    exercise = point["latest_exercise"]
    if exercise is not None and (
        not isinstance(exercise, dict) or set(exercise) != {"question", "answer"}
        or not short_text(exercise["question"], 600)
        or (exercise["answer"] is not None and not short_text(exercise["answer"], 1200))
    ):
        raise BridgeError("invalid_checkpoint", "最近一题应含题面及原答，未作答可留空。")
    return point


def locate_rows(workspace: Path, checker, ledger: str, ids: list[str]) -> Json:
    if ledger not in checker.FILES:
        raise BridgeError("unknown_ledger", "仅支持现有三线台账。")
    wanted = set(ids)
    found = {}
    for row in checker.read_table(workspace / ledger):
        key = row["ID"]
        if key in wanted:
            if key in found:
                raise BridgeError("unknown_item", f"台账 ID 重复：{key}。")
            found[key] = row
    missing = wanted.difference(found)
    if missing:
        raise BridgeError("unknown_item", "台账缺少 ID：" + "、".join(sorted(missing)))
    return found


def updated_row(row: Json, task: Json, result: Json, today: date, due: date) -> Json:
    changed = dict(row)
    old_due = date.fromisoformat(row["复测日期"]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["复测日期"]) else None
    changed["复测日期"] = min(old_due, due).isoformat() if old_due and old_due > today else due.isoformat()
    if row["学习经历"] in {"未讲", "待核"}:
        changed["学习经历"] = "已讲"
    outcome = OUTCOMES[result["outcome"]]
    changed["验收状态"] = f"{outcome}，待独立复测"
    if task["ledger"] == "算法台账.md":
        changed["循环"] = "是"
    marker = f"LCB:{task['task_id']}"
    before = row["验收状态"]
    changed["依据"] = f"{row['依据']} {marker} 教学交接：{outcome}。原状态：{before}。".strip()
    return changed


def replace_current_row(text: str, checker, row: Json) -> str:
    beginning, body = text.split(checker.START, 1)
    current, ending = body.split(checker.END, 1)
    pattern = re.compile(r"^\|[ \t]*" + re.escape(row["ID"]) + r"[ \t]*\|[^\r\n]*", re.MULTILINE)
    line = "| " + " | ".join(row[key] for key in checker.REQUIRED) + " |"
    updated, count = pattern.subn(lambda _: line, current)
    if count != 1:
        raise BridgeError("ledger_changed", "当前状态区块无法唯一定位目标行。")
    return beginning + checker.START + updated + checker.END + ending


def update_ledger(workspace: Path, task: Json, results: list[Json], today: date, due: date) -> Json:
    checker = load_checker()
    path = workspace / task["ledger"]
    if path.is_symlink():
        raise BridgeError("ledger_changed", "目标台账不能是符号链接。")
    original = path.read_bytes()
    text = original.decode("utf-8")
    rows = task.get("batch_rows", {task["item_id"]: task["row_at_pause"]})
    touched = [i["item_id"] for i in results if i["outcome"] != "not_started"]
    current = locate_rows(workspace, checker, task["ledger"], touched)
    reviews = {}
    for result in results:
        if result["outcome"] == "not_started":
            continue
        key = result["item_id"]
        row = current[key]
        # Recover after the ledger commit and before the state commit.
        if f"LCB:{task['task_id']} 教学交接：" in row["依据"]:
            reviews[key] = row["复测日期"]
            continue
        if row != rows[key]:
            raise BridgeError("ledger_changed", f"{key} 已修改，成果已留存，需人工对账。")
        revised = updated_row(row, task, result, today, due)
        text = replace_current_row(text, checker, revised)
        reviews[key] = revised["复测日期"]
    if text.encode("utf-8") == original:
        return reviews
    with tempfile.TemporaryDirectory(prefix="lcb-ledger-check-") as directory:
        stage = Path(directory)
        for name in checker.FILES:
            contents = text.encode("utf-8") if name == path.name else (workspace / name).read_bytes()
            (stage / name).write_bytes(contents)
        errors = checker.audit(stage, today)["errors"]
        if errors:
            raise BridgeError("ledger_check_failed", "台账只读校验失败：" + "；".join(errors[:5]))
    if path.read_bytes() != original:
        raise BridgeError("ledger_changed", "台账在写入前发生变化，请重新恢复。")
    atomic_write(path, text)
    return reviews


def resume_receipt(task: Json, status: str) -> Json:
    if "batch" in task:
        return {"status": status, **{key: task[key] for key in
                ("task_id", "result_turn_id", "outcomes", "next_review", "pending")}}
    return {"status": status, "task_id": task["task_id"], "item_id": task["item_id"],
            "result_turn_id": task["result_turn_id"], "next_review": task["next_review"],
            "outcome": task.get("outcome"), "retest_points": task.get("retest_points", [])}


def checkpoint_receipt(task: Json, status: str) -> Json:
    point = task["checkpoint"]
    return {"status": status, "phase": task["phase"], "task_id": task["task_id"],
            "item_id": task["item_id"], "conversation_id": task["conversation_id"],
            "current_point": point["current_point"], "next_action": point["next_action"]}


def read_transcript(source: str) -> Json:
    if source == "-":
        text = sys.stdin.read(MAX_TRANSCRIPT + 1)
    else:
        with Path(source).open(encoding="utf-8") as stream:
            text = stream.read(MAX_TRANSCRIPT + 1)
    if len(text) > MAX_TRANSCRIPT:
        raise BridgeError("oversized_transcript", "会话数据过长，请仅传入当前交接所需的轮次。")
    return read_object(text)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    bind = sub.add_parser("bind")
    bind.add_argument("conversation_id")
    sub.add_parser("account-switch")
    rebind = sub.add_parser("rebind-account")
    rebind.add_argument("conversation_id")
    rebind.add_argument("--memory")
    export = sub.add_parser("export-recovery")
    export.add_argument("--memory")
    prepare = sub.add_parser("prepare")
    for option in ("ledger", "item-id", "context", "goal"):
        prepare.add_argument(f"--{option}", required=True)
    prepare.add_argument("--park-paused", action="store_true")
    batch = sub.add_parser("prepare-batch")
    batch.add_argument("--ledger", required=True)
    batch.add_argument("--goal", required=True)
    batch.add_argument("--items", default="-")
    batch.add_argument("--park-paused", action="store_true")
    checkpoint = sub.add_parser("checkpoint")
    checkpoint.add_argument("--transcript", default="-")
    continuation = sub.add_parser("continue")
    continuation.add_argument("--conversation-id")
    continuation.add_argument("--task-id")
    continuation.add_argument("--from-last-checkpoint", action="store_true")
    resume = sub.add_parser("resume")
    resume.add_argument("--transcript", default="-")
    resume.add_argument("--due", required=True, type=date.fromisoformat)
    resume.add_argument("--today", type=date.fromisoformat)
    cancel = sub.add_parser("cancel")
    cancel.add_argument("task_id")
    return parser.parse_args()


def run(args: argparse.Namespace) -> Json:
    bridge = Bridge(args.workspace)
    if args.action == "status":
        return bridge.status()
    if args.action == "bind":
        return bridge.bind(args.conversation_id)
    if args.action == "account-switch":
        return bridge.switch_account()
    if args.action in {"rebind-account", "export-recovery"}:
        memory = read_transcript(args.memory) if args.memory else {}
        if args.action == "export-recovery":
            return bridge.export_recovery(memory)
        return bridge.rebind_account(args.conversation_id, memory)
    if args.action == "prepare-batch":
        return bridge.prepare(args.ledger, "", "", args.goal, args.park_paused, read_transcript(args.items))
    if args.action == "prepare":
        return bridge.prepare(args.ledger, args.item_id, args.context, args.goal, args.park_paused)
    if args.action == "checkpoint":
        return bridge.checkpoint(read_transcript(args.transcript))
    if args.action == "continue":
        return bridge.continue_teaching(args.conversation_id, args.task_id, args.from_last_checkpoint)
    if args.action == "cancel":
        return bridge.cancel(args.task_id)
    today = args.today or datetime.now(timezone(timedelta(hours=8))).date()
    return bridge.resume(read_transcript(args.transcript), today, args.due)


def main() -> int:
    try:
        receipt = run(arguments())
    except BridgeError as exc:
        print(json.dumps({"status": exc.code, "message": str(exc)}, ensure_ascii=False))
        return 2
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"status": "invalid_input_or_state", "message": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(receipt, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
