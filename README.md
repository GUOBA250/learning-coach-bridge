<div align="center">
  <h1>Learning Coach Bridge</h1>
  <p><a href="README_EN.md">English</a></p>
  <p><em>在 ChatGPT 直接学习，回到 Codex 继续原来的学习任务。</em></p>
  <p>
    <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB">
    <img alt="Codex Desktop" src="https://img.shields.io/badge/Codex-Desktop-0A66C2">
  </p>
</div>

Learning Coach Bridge 把 Codex 里选好的学习任务交给原生 ChatGPT。你可以在那里看图、追问和做练习。回到 Codex 后，它读回教学成果，更新原来的学习台账，并安排独立复测。中途想停，也可以把断点带到另一个 ChatGPT 会话。

同一台账的多题补讲支持 [prepare-batch](handoff.md#集中补讲)。整批只需一次「教学结束」。提前收口保留未讲项和仍卡住的题，换号后从本地记录续接。

## 可以怎么用

| 你想做什么 | 这样说 | 它做什么 |
| --- | --- | --- |
| 深讲一个卡点 | 在 Codex 说「让 ChatGPT 用图讲讲微任务什么时候执行」 | 用当前台账题目和卡点建立教学任务 |
| 暂停教学 | 在 ChatGPT 说「保存断点」，回 Codex 说「保存教学断点」 | 保存已讲内容、理解障碍、最近一题及原答、剩余练习和下一步 |
| 换会话续讲 | 新建一个 ChatGPT 会话，发送唯一识别消息，再在 Codex 说「换到这个会话继续」 | 把原任务和最新断点发到新会话，从下一步开始 |
| 换账号继续学 | 在 Codex 说「我换 ChatGPT 账号了」，按提示绑定新账号中的会话 | 解绑旧会话，从本地画像和断点恢复教学 |
| 完成教学 | 在 ChatGPT 说「教学结束」，回 Codex 说「继续学习」 | 校验成果，更新原台账行并安排独立复测 |

## 安装与绑定

需要 Python 3.10+、[Learning Coach Skill](https://github.com/GUOBA250/learning-coach-skill) 和支持原生 ChatGPT 消息发送与回读的 Codex 桌面端。CLI 使用 Unix 文件锁，已在 macOS 验证。已有工作区可以沿用三份台账。新工作区先准备八股、算法和项目台账，并给题目分配稳定 ID。 [台账设置](https://github.com/GUOBA250/learning-coach-skill#本地台账与个性化)

从学习工作区根目录安装 Skill 并克隆 Bridge。

```bash
npx learning-coach-skill install --codex
git clone https://github.com/GUOBA250/learning-coach-bridge.git Learning-Coach-Bridge
```

1. 在桌面 Chat 手动新建教学会话，发送一条唯一识别消息。
2. 回到同一个 Codex 工作区，把识别消息告诉 Codex，让它定位并核对会话。已经知道会话 ID 时，可以替换示例值并运行下方绑定命令。
3. 在工作区 `AGENTS.md` 中加入「深度教学交接、保存教学断点、换会话和继续学习按 `Learning-Coach-Bridge/handoff.md` 执行」。 [Codex 交接入口](handoff.md)

```bash
python3 Learning-Coach-Bridge/bridge.py --workspace . bind "YOUR_VERIFIED_CONVERSATION_ID"
```

## 两个仓库怎么配合

| 仓库 | 职责 |
| --- | --- |
| [Learning Coach Skill](https://github.com/GUOBA250/learning-coach-skill) | 选题、排课、学习记录、闭卷验收和错题复测，可以独立使用 |
| [Learning Coach Bridge](https://github.com/GUOBA250/learning-coach-bridge) | 把深度教学交给原生 ChatGPT，保存断点，回收成果，再交回 Codex 验收 |

## 一次完整学习

1. **在 Codex 选题。** 比如复习事件循环时已经能答出 `A → C → B`，但讲不清 `B` 为什么要等。Codex 把这个卡点发给 ChatGPT。
2. **在 ChatGPT 追问。** 沿用 A/B/C 示例来说明调用栈和微任务队列。需要休息时，保存当前讲到哪一步。
3. **回 Codex 续接。** 未讲完就从断点继续，讲完就将教学成果写入原台账。正式掌握程度由下一次独立作答判断。

## 设计原则

- **教学与验收各自记录。** 结构化成果说明讲过什么和还需要练什么，独立成绩由 Codex 根据闭卷实答记录。
- **从最新断点继续。** 换会话保留任务 ID，更换教学分段。旧分段的回复不会覆盖新断点。
- **同步到了再写账。** 回复还没同步、结果不完整或任务 ID 不匹配时，保留当前状态。同一份成果只导入一次。
- **复用现有台账。** Bridge 的本地状态负责交接与恢复，三份台账继续记录学习进度。

## 更换 ChatGPT 账号

在 Codex 说「我换 ChatGPT 账号了」。登录和新建 Chat 由你完成。Codex 核对新会话后，从本地选取技术基础、目标、教学偏好、当前任务和最近断点，生成一份精简恢复包并发给新会话。已有计划和正式进度仍按原台账处理。未保存到本地的旧会话内容保持未知。

原生消息通道暂时不可用时，Codex 可将恢复包导出到 `.learning-coach-bridge/recovery.json`，供你手动交给新会话。包中不需要旧账号凭证或聊天历史。 [换号与导出流程](handoff.md#更换-chatgpt-账号) · [可迁移教学指令](teaching-instructions.md)

换号流程已用隔离账号与会话标识验证。真实账号之间的登录、会话发现与发送仍待验证。

## 本地状态与目录

会话绑定、教学断点和成果保存在学习工作区的 `.learning-coach-bridge/`。私人画像、真实台账和运行状态留在本地。若启用备用连接器，可将 `/.learning-coach-bridge/` 加入工作区的 `.c2cignore`。

```text
Learning-Coach-Bridge/
├── bridge.py        # 本地交接、断点恢复和成果导入
├── handoff.md       # Codex 执行步骤与降级流程
├── teaching-instructions.md # 可迁移的 ChatGPT 教学指令
├── test_bridge.py   # 隔离台账与断点回归测试
├── README.md
└── README_EN.md
```

## 常见问题

**需要长期用同一个 ChatGPT 会话吗？** 可以重用，也可以随时保存断点后换会话。当前版本由你手动新建会话。

**在 ChatGPT 说完「教学结束」后，为什么还要回 Codex？** 回到 Codex 输入「继续学习」会触发成果回读和复测安排。如果消息仍在同步，稍后重试即可。

**原生通道不可用时怎么继续？** Codex 可以保留断点并进行本地辅导。已有授权且连接正常时，也可以用 `codex-with-chatgpt` 辅助。 [降级流程](handoff.md#中断与降级)

## 本地验证

在 Bridge 仓库根目录运行以下命令。测试使用临时台账。

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```
