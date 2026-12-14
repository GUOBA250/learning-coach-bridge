<div align="center">
  <h1>Learning Coach Bridge</h1>
  <p><a href="README.md">中文</a></p>
  <p><em>Learn in ChatGPT, then pick up the same study task in Codex.</em></p>
  <p>
    <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
    <img alt="Codex Desktop" src="https://img.shields.io/badge/Codex-Desktop-0A66C2">
  </p>
</div>

Learning Coach Bridge hands a study task from Codex to native ChatGPT. Use ChatGPT for diagrams, follow-up questions, and practice. Back in Codex, the coach reads the lesson outcome, updates the existing ledger, and schedules an independent retest. You can save a checkpoint and bring it to a new ChatGPT conversation.

For several items in one ledger, use [prepare-batch](handoff.md#集中补讲). End the batch once, even when stopping early. Pending items survive lesson and account changes in the same local workspace.

## What you can do

| Goal | What to say | What happens |
| --- | --- | --- |
| Work through a difficult topic | Ask Codex to have ChatGPT diagram when microtasks run | Codex sends the current ledger item and the specific question you are stuck on |
| Pause a lesson | Send **保存断点** (“Save checkpoint”) in ChatGPT, then **保存教学断点** in Codex | Bridge saves the material covered, remaining gaps, your latest answer, and the next step |
| Continue in a new ChatGPT conversation | Create a new Chat, send a unique identifying message, and ask Codex to switch to it | The same task resumes from the saved checkpoint |
| Continue after changing accounts | Tell Codex **我换 ChatGPT 账号了** (“I switched ChatGPT accounts”) and bind a chat in the new account | Codex detaches the old chat and restores the lesson from local records |
| Complete the lesson | Send **教学结束** (“End the lesson”) in ChatGPT, then **继续学习** (“Continue studying”) in Codex | Codex validates the outcome, updates the existing ledger entry, and schedules an independent retest |

## Setup

Use Python 3.10+, [Learning Coach Skill](https://github.com/GUOBA250/learning-coach-skill/blob/main/README_EN.md), and the Codex desktop app with native ChatGPT messaging and conversation reading available. The CLI uses Unix file locks and has been verified on macOS. Keep your existing three ledgers. For a new workspace, set up ledgers for fundamentals, algorithms, and projects, then give each study item a stable ID. [Local records setup](https://github.com/GUOBA250/learning-coach-skill/blob/main/README_EN.md#local-records-and-personalization)

From the root of your study workspace, install the Skill and clone Bridge.

```bash
npx learning-coach-skill install --codex
git clone https://github.com/GUOBA250/learning-coach-bridge.git Learning-Coach-Bridge
```

1. Create a teaching conversation in desktop Chat and send a unique identifying message.
2. Return to the same Codex workspace and give Codex that message so it can locate and verify the conversation. If you have the verified conversation ID, replace the placeholder in the binding command below.
3. Add a line to your workspace `AGENTS.md` directing Codex to follow `Learning-Coach-Bridge/handoff.md` for teaching handoffs, checkpoint saves, conversation switches, and study resumption. [Codex handoff instructions in Chinese](handoff.md)

```bash
python3 Learning-Coach-Bridge/bridge.py --workspace . bind "YOUR_VERIFIED_CONVERSATION_ID"
```

## How the two repositories work together

| Repository | Responsibility |
| --- | --- |
| [Learning Coach Skill](https://github.com/GUOBA250/learning-coach-skill/blob/main/README_EN.md) | Plans study, selects questions, maintains the ledgers, and runs closed-book assessments and retests. It also works on its own. |
| [Learning Coach Bridge](https://github.com/GUOBA250/learning-coach-bridge) | Hands deep lessons to native ChatGPT, preserves checkpoints, and brings lesson outcomes back to Codex for assessment. |

## A typical lesson

1. **Choose a topic in Codex.** You know the event loop example prints `A → C → B`, but you cannot explain why `B` has to wait. Codex sends that specific gap to ChatGPT.
2. **Ask follow-up questions in ChatGPT.** Use the same A/B/C example to explore the call stack and microtask queue. Save the current step if you need a break.
3. **Return to Codex.** Resume an unfinished lesson from its checkpoint, or record a completed lesson in the original ledger. A later independent answer provides the evidence for assessment.

## Design principles

- **Record teaching and assessment separately.** The lesson outcome says what was covered and what still needs practice. Codex records the independent result after a closed-book response.
- **Resume from the latest checkpoint.** A conversation switch keeps the task ID and starts a new teaching segment. Older replies cannot replace that checkpoint.
- **Wait for a valid outcome before writing.** Pending, incomplete, or mismatched replies leave the task paused. A result is imported once.
- **Use the existing ledgers.** Bridge stores handoff state. The three study ledgers remain the source of progress.

## Switching ChatGPT accounts

Tell Codex that you switched accounts. Sign in to the new account yourself and create a native Chat. Once Codex verifies that chat, it builds a compact recovery package from your local profile, teaching preferences, current task, and saved checkpoint. The existing plan and ledgers continue to govern your study. Progress that was never saved locally remains unknown.

If native messaging is unavailable, Codex can export `.learning-coach-bridge/recovery.json` for manual recovery. The package needs no credentials or conversation history from your old account. [Account-switch and export workflow in Chinese](handoff.md#更换-chatgpt-账号) · [Portable teaching instructions](teaching-instructions.md)

The account-switch workflow has been tested using isolated account and conversation identifiers. Sign-in, conversation discovery, and message delivery across two real accounts have yet to be verified.

## Local state and repository layout

Conversation bindings, checkpoints, and validated outcomes live in `.learning-coach-bridge/` at the study workspace root. Keep private profiles, real ledgers, and runtime files local. If you use the fallback connector, add `/.learning-coach-bridge/` to the workspace's `.c2cignore`.

```text
Learning-Coach-Bridge/
├── bridge.py        # Local handoff, recovery, and outcome import
├── handoff.md       # Codex workflow and fallback
├── teaching-instructions.md # Portable ChatGPT teaching instructions
├── test_bridge.py   # Isolated ledger and checkpoint tests
├── README.md
└── README_EN.md
```

## FAQ

**Do I have to keep using one ChatGPT conversation?** You can reuse a conversation or save a checkpoint and switch. In the current version, you create the new chat yourself.

**Why return to Codex after ending a lesson?** Sending **继续学习** (“Continue studying”) in Codex triggers readback and retest scheduling. If the reply is still syncing, try again later.

**What happens when the native channel is unavailable?** Codex can keep the checkpoint and continue with local coaching. `codex-with-chatgpt` is an optional fallback when connected and authorized. [Fallback instructions](handoff.md#中断与降级)

## Local verification

Run the tests from the Bridge repository. They use temporary ledgers.

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```
