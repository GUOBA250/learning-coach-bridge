# Learning Coach Bridge

[中文](README.md) · English

Continue a Codex study task in a native ChatGPT conversation. Use ChatGPT for explanations, diagrams, and interactive practice. Return to Codex to record the lesson outcome and schedule an independent retest.

## How the repositories work together

- **Learning Coach Skill** handles study plans, question selection, source-code walkthroughs, independent assessment, and the three local study ledgers. You can use it on its own. [Learning Coach Skill repository](https://github.com/GUOBA250/learning-coach-skill/blob/main/README_EN.md)
- **Learning Coach Bridge** hands a selected study task to native ChatGPT, preserves checkpoints, and returns the lesson outcome to Codex. It uses the Skill's ledger format and read-only checker. Codex remains responsible for writing records and grading independent work.

## Setup

Use Python 3 and the Codex desktop app with native ChatGPT messaging and conversation reading available. Keep your existing study ledgers. For a new workspace, follow the Skill's [local records setup](https://github.com/GUOBA250/learning-coach-skill/blob/main/README_EN.md#local-records-and-personalization) and give each study item a stable ID.

Run these commands from the root of your study workspace.

```sh
npx learning-coach-skill install --codex
git clone https://github.com/GUOBA250/learning-coach-bridge.git Learning-Coach-Bridge
```

Create a normal conversation in desktop Chat and send a unique identifying message. Return to the same Codex workspace and ask it to locate, verify, and bind that conversation. You can also replace the placeholder with the verified conversation ID and run this command from the workspace root.

```sh
python3 Learning-Coach-Bridge/bridge.py --workspace . bind "YOUR_VERIFIED_CONVERSATION_ID"
```

In your workspace `AGENTS.md`, tell Codex to follow `Learning-Coach-Bridge/handoff.md` for teaching handoffs, checkpoint saves, conversation switches, and study resumption. [Codex handoff instructions in Chinese](handoff.md)

## Study workflow

1. Ask Codex for a deep explanation, a diagram, or another pass through a difficult topic. The Skill selects the ledger item, sends the relevant context to ChatGPT, and pauses that task.
2. To pause a lesson, send **保存断点** (“Save checkpoint”) in ChatGPT and then **保存教学断点** (“Save the teaching checkpoint”) in Codex. The checkpoint includes the current topic, what was covered, blockers, the latest exercise and your answer, remaining practice, the next teaching step, your learning state, and your preferences.
3. Send **继续学习** (“Continue studying”) in Codex to resume. To switch conversations, create a new native Chat, send a unique identifying message, and tell Codex to switch. Bridge passes along the checkpoint without requiring you to copy the earlier conversation.
4. When the lesson is complete, send **教学结束** (“End the lesson”) in ChatGPT and **继续学习** in Codex. Codex reads and validates the result, updates the existing ledger entry, and schedules an independent retest. If the result is still syncing, try again later.

Bridge handles one active lesson at a time, with saved tasks available to resume later. Changing conversations keeps the learning task ID and starts a new teaching segment. Coaching outcomes are recorded separately from independent results. You create new ChatGPT conversations and trigger the readback by returning to Codex. [Detailed workflow and fallback](handoff.md)

## Local verification

Run the tests from the Bridge repository.

```sh
python3 -m unittest discover -s . -p 'test_*.py'
```

Runtime files live in `.learning-coach-bridge/` at the root of your study workspace. This directory contains the default conversation binding, the current task, teaching checkpoints, parked tasks, and validated results. Add `/.learning-coach-bridge/` to the workspace's `.c2cignore` if you use the fallback connector. Keep runtime files, private profiles, and real ledgers local.
