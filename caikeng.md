# Human-in-the-loop 编辑后重复发送邮件

## 现象

在邮件发送的人工审批弹窗中点击 `Edit`，修改正文后点击“确认修改”。浏览器可以看到一次 `POST /api/chat/send` 请求，随后邮件工具已经执行成功；但页面没有显示发送结果，过一会儿又弹出一份内容为**修改前**的邮件审批弹窗。若继续审批，还可能再次发送邮件。

这很容易被误判为：

- 前端在点击“确认修改”后刷新了页面；
- `edit` 决策没有生效，仍使用了旧参数；
- 前端重复发起了请求。

实际原因并不是以上三者。

## 如何发现

先在浏览器 Network 面板确认：点击“确认修改”只发出了一次 `POST /api/chat/send`。项目中也没有 `location.reload()`、表单提交或页面跳转代码，因此“页面刷新”只是弹窗被重新渲染造成的视觉效果。

随后在后端 `generate_sse()` 的 `updates` 分支打印状态更新：

```python
logger.info("updates: %s", data)
```

一次复现得到的关键日志如下（字段已简化）：

```text
Command(resume={decisions: [{
  type: edit,
  edited_action: {name: send, args: {body: 好的123}}
}]})

HumanInTheLoopMiddleware.after_model
  -> tool_calls: send(... body: 好的123)

tools
  -> ToolMessage: 邮件已发送至 ...，内容：好的123

model
  -> tool_calls: send(... body: 好的)

__interrupt__
  -> action_requests: [send(... body: 好的)]
```

这说明：编辑后的 `send(body="好的123")` 已经真正执行成功；之后出现的是模型新生成的、使用原始正文“好的”的第二个 `send` 调用。

## 调用链分析

前端的“确认修改”会调用：

```js
sendInterruptDecision({ type: 'edit', edited_action: editedAction })
```

后端把决策包装为：

```python
Command(resume={"decisions": [interrupt_decision]})
```

`edit` 决策会将被中断的工具调用替换为编辑后的参数，然后继续执行图。因此第一次 `send` 是预期行为。

默认 Agent 的工具循环是：

```text
模型请求工具
→ 执行工具
→ 写入 ToolMessage
→ 再调用模型，由模型决定下一步
```

第一次 `send` 成功后，框架会再次把历史消息和 `ToolMessage` 交给模型。系统提示词没有要求“邮件发送成功后结束”，而历史里又保留着原始邮件意图。此时模型错误地再次请求 `send(body="好的")`。

由于 `send` 被配置为：

```python
HumanInTheLoopMiddleware(interrupt_on={"send": True})
```

第二个 `send` 会再次触发 `__interrupt__`。前端收到 SSE 的 `interrupt` 事件后执行 `showHitlModal()`，按新的中断数据重建弹窗；因为这份新请求使用的是原始正文，用户便看到修改前的邮件弹窗再次出现。

## 解决方案

### 1. 让发送工具直接结束 Agent

发送成功后不需要再让模型决定下一步。为 `send` 工具加上 `return_direct=True`：

```python
@tool(return_direct=True)
def send(to: str, subject: str, body: str) -> str:
    return f"邮件已发送至 {to}，主题：{subject}，内容：{body}"
```

执行路径变为：

```text
send(编辑后的内容) 成功
→ 直接结束图
→ 不再调用模型
→ 不会产生第二个 send 或第二次人工审批
```

这是控制流上的约束，比只在提示词中要求“不要重复发送”可靠；提示词只能降低模型重复调用的概率，不能保证禁止。

### 2. 将工具结果回传给前端

`return_direct=True` 会跳过后续模型调用，因此不会产生用于总结结果的 `AIMessage`。结果仍存在于：

```text
ToolMessage(content="邮件已发送至 ...")
```

当前 SSE 只转发 `AIMessage`，会导致前端看不到成功文案。应在 `generate_sse()` 中同时转发 `send` 工具的 `ToolMessage`：

```python
if isinstance(token, AIMessage) and token.content:
    content = token.content
elif isinstance(token, ToolMessage) and token.name == "send":
    content = token.content
```

这样前端仍可显示“邮件已发送至……”，但不需要让模型再执行一次推理。

## 验证标准

1. 编辑正文并提交最终决策后，日志中只出现一次 `send` 工具执行。
2. `send` 的参数是修改后的正文。
3. 工具执行后不再出现新的模型 `tool_calls: send(...)`。
4. 前端显示一次发送成功文案，不会重新弹出旧邮件审批框。
