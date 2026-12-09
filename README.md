# Learning Coach Bridge

中文 · [English](README_EN.md)

在 Codex 的学习任务与一个已建的原生 ChatGPT 教学会话之间传递任务和成果。Codex 负责排课、台账和独立验收。你在 ChatGPT 直接听课、看图和追问。

## 两个仓库怎么配合

- **Learning Coach Skill** 在 Codex 里负责学习计划、题目选择、源码分析、独立验收、错题复测和三线台账。可以单独使用。 [学习教练仓库](https://github.com/GUOBA250/learning-coach-skill)
- **Learning Coach Bridge** 在需要深讲时把当前学习任务交给原生 ChatGPT，会话中断时保存断点，完成后把教学成果交还给 Codex。Bridge 复用 Skill 的台账格式和只读检查器，Codex 继续负责写账与评分。

## 安装与绑定

需要 Python 3、已安装 Learning Coach Skill 的 Codex 桌面客户端，以及可发送和回读原生 ChatGPT 消息的桌面工具。已有学习工作区可沿用原来的三份台账。新工作区先按 Skill 的[本地台账设置](https://github.com/GUOBA250/learning-coach-skill#本地台账与个性化)初始化，并为要学习的题目保留稳定 ID。

在学习工作区根目录运行以下命令。

```sh
npx learning-coach-skill install --codex
git clone https://github.com/GUOBA250/learning-coach-bridge.git Learning-Coach-Bridge
```

在桌面 Chat 手动新建一个教学会话，发送一条唯一识别消息。回到同一个 Codex 工作区，把识别消息告诉 Codex，让它通过原生工具定位、核对并绑定会话。也可以把下面的示例值替换为已核实的会话 ID，再从工作区根目录运行。

```sh
python3 Learning-Coach-Bridge/bridge.py --workspace . bind "YOUR_VERIFIED_CONVERSATION_ID"
```

在工作区 `AGENTS.md` 写明「深度教学交接、保存教学断点、换会话和继续学习按 `Learning-Coach-Bridge/handoff.md` 执行」，让后续 Codex 聊天能找到入口。 [完整交接流程](handoff.md)

## 使用流程

1. 当你需要深讲、图解或重教时，学习教练用当前台账 ID 创建交接并发送教学上下文，暂停这项任务。
2. 在 ChatGPT 输入「保存断点」可暂停教学。回到 Codex 说「保存教学断点」，Codex 保存当前知识点、已讲内容、理解障碍、最近题目和原答、剩余练习、下一步、学生状态与教学偏好。
3. 回到 Codex 说「继续学习」可在原会话续讲。要换会话时，先在桌面 Chat 创建并发送一条简短的识别消息，再告诉 Codex 要换到那条会话。Codex 自动送入断点与必要的台账考点，不需要复制之前的课堂记录。
4. 已完成教学时在 ChatGPT 输入「教学结束」，回到 Codex 说「继续学习」。Codex 验证成果后更新当前台账行并安排独立复测。回读尚未同步时，可稍后重试。

一次只进行一项教学。需要换主题时可以先暂存已保存的任务，以后按任务 ID 续接。切换会话会更换教学分段 ID，保留学习任务 ID。教学成果按辅导证据处理，独立成绩由 Codex 根据闭卷实答单独记录。当前版本由你手动创建原生会话及回 Codex 触发回读。原生通道不可用时，可以按交接流程降级。

[Codex 交接入口](handoff.md) · [本地命令](bridge.py)

## 本地验证

```sh
python3 -m unittest discover -s . -p 'test_*.py'
```

运行状态保存在学习工作区的 `.learning-coach-bridge/`。`config.json` 保存默认会话，`state.json` 保存当前任务、最新断点、会话绑定和暂存任务，`result-<任务ID>.json` 保存经校验的最终教学结果。把 `/.learning-coach-bridge/` 加到工作区的 `.c2cignore` 可将运行目录排除在备用连接器的读取范围外。私人画像、真实台账和运行状态应留在本地。
