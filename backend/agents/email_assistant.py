from langchain.agents import create_agent
from langchain.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langchain.tools import tool, ToolRuntime
from langchain.agents import AgentState
from langchain.agents.middleware import wrap_model_call, dynamic_prompt, HumanInTheLoopMiddleware
from langchain.agents.middleware import ModelRequest, ModelResponse
from typing import Callable, Any
from langgraph.types import Command
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from common.logger import logger
import os
# 加载环境变量
from dotenv import load_dotenv
import json
import aiosqlite

load_dotenv()

# state信息，用于记录邮箱登陆授权状态
class AuthenticatedState(AgentState):
    authenticated: bool

# 创建模型
# 初始化模型
model = init_chat_model(
    model = "qwen3.5-plus",# 多模态模型，用于图片理解
    model_provider = "openai",  
    base_url = os.getenv("DASHSCOPE_BASE_URL"),  # 替换为实际的基础URL
    api_key = os.getenv("DASHSCOPE_API_KEY")  # 替换为实际的API密钥
)

# 创建工具

# 模拟用户邮箱鉴权
@tool
def authenticate(email: str, password: str, runtime: ToolRuntime) -> Command :
    """模拟用户邮箱鉴权"""
    # 初始化
    aunthenticated = False
    message = "邮箱鉴权失败，请检查邮箱和密码是否正确。"
    if email == "tianxiaorong@qq.com" and password == "123456":
        aunthenticated = True
        message = "邮箱鉴权成功！"
    # 更新状态
    return Command(
        update={
            "aunthenticated": aunthenticated,
            "messages":[ToolMessage(content=message,tool_call_id =runtime.tool_call_id)]
        }
    )


# 模拟收邮件
@tool
def receive() -> list[dict]:
    """模拟收邮件"""
    emails = [
        {
            "subject": "周末见个面？",
            "content": """
                嗨 虎哥，
                我下周会去城里，不知道我们有没有机会一起喝杯咖啡？

                祝好，简
            """,
            "from": "jane@itcast.cn",
            "status": "unread"
        },
        {
            "subject": "周五会议",
            "content": """
                嗨 虎哥，
                非常抱歉，我周五的会议无法准时参加了，能不能重新安排个时间？

                祝好，小李
            """,
            "from": "lixiaolong@itcast.cn",
            "status": "checked"
        }
    ]

    return emails

# 模拟发邮件
@tool(return_direct=True)
def send(to: str, subject: str, body: str) -> str:
    """模拟发邮件"""
    # 这里可以调用实际的邮件发送接口
    return f"邮件已发送至 {to}，主题：{subject}，内容：{body}"

# 动态工具中间件，用户授权前后能够使用的工具是不同的。前：authenticate，后：receive, send
@wrap_model_call
async def dynamic_tools_middleware(
    request:ModelRequest,
    handler:Callable[[ModelRequest],ModelResponse]
) -> ModelResponse:
    authenticated = request.state.get("authenticated", False)
    if authenticated:
        tools = [receive, send]
    else:
        tools = [authenticate]
    # 重写工具列表
    request.override(tools=tools)
    return await handler(request)

# 动态提示词中间件，用户授权前后模型提示词是不同的。
# @wrap_model_call
@dynamic_prompt
def dynamic_prompt_middleware(
    request: ModelRequest,
    # handler: Callable[[ModelRequest],ModelResponse]
) -> ModelResponse:
    unauthenticated_prompt = """你是邮箱助手，为了系统安全，请先进行邮箱鉴权。"""
    authenticated_prompt = "你是邮箱助手，你可以收发邮件."
    authenticated = request.state.get("authenticated",False)
    prompt = ""
    if authenticated:
        prompt = authenticated_prompt
    else:
        prompt = unauthenticated_prompt
    # request.override(system_prompt=prompt)
    # return handler(request)
    return prompt

# 短期记忆，用于记住一个sessiong会话内的内容
checkpointer = InMemorySaver()

# 拼装agent

agent = create_agent(
    model=model,
    tools=[authenticate, receive, send], #全部工具
    checkpointer=checkpointer,
    state_schema=AuthenticatedState,
    middleware=[
        dynamic_tools_middleware,
        dynamic_prompt_middleware,
        HumanInTheLoopMiddleware(
            interrupt_on={ # 定义在哪些状态下需要人工介入
                "authenticated": False,
                "receive": False,
                "send": True
            }
        )
    ]
)

# 设置会话id
config = {"configurable": {"thread_id": "email_assistant_session_001"}}

# 调用模型

"""
需要注意的是，由于HITL并不是模型的能力，而是LangChain利用wrap_tool_call在模型调用工具前后的一种拦截行为。因此采用messages模式只能看到模型返回的消息，无法看到interrupt中断信息
"""

# response = agent.stream(
#     {"messages":[HumanMessage(content="帮我查看邮件,tianxiaorong@qq.com,123456")]},
#     # {"messages": [HumanMessage("帮我回复Jane，告诉她很期待她能来，问问具体时间")]},
#     # Command(
#     #     resume={
#     #         "decisions": [
#     #             {
#     #                 "type": "reject",
#     #                 # 告知AI拒绝的原因
#     #                 "message": "语气太书面了，这不是工作邮件，Jane是我的好朋友，回复自然一点。"
#     #             }
#     #         ]
#     #     }
#     # ),
#     config=config,
#     stream_mode= ["messages", "updates"],
#     version="v2"
# )


def print_chunk(chunk: dict[str, Any]):
    type = chunk["type"]
    data = chunk["data"]
    if type == "messages":
        token, metadata = data
        if isinstance(token, AIMessage) and token.content:
            print(token.content, end="", flush=True)
    elif type == "updates":
        print("")
        print("=================updates=====================")
        print(data)

# for chunk in response:
#     print_chunk(chunk)


# 查看会话消息
# print(checkpointer.get(config))
# print(agent.get_state(config))

# 查看历史消息
def get_messages(thread_id: str) -> dict:
    """获取会话历史，如果存在中断则返回中断信息"""

    config = {"configurable": {"thread_id": thread_id}}
    state = agent.get_state(config)
    if state is None or not state.values:
        return {"messages": []}

    messages = state.values.get("messages", [])

    # 转换消息格式
    result = []
    for msg in messages:
        if not msg.content:
            continue
        if isinstance(msg, HumanMessage):
            result.append({"role": "user", "content": msg.content})
        elif isinstance(msg, AIMessage):
            result.append({"role": "assistant", "content": msg.content})

    response = {"messages": result}

    # 检查是否存在中断
    interrupts = None
    if hasattr(state, 'interrupts') and state.interrupts:
        interrupts = state.interrupts
    elif hasattr(state, 'tasks') and state.tasks:
        for task in state.tasks:
            if hasattr(task, 'interrupts') and task.interrupts:
                interrupts = task.interrupts
                break

    if interrupts:
        response["has_interrupt"] = True
        response["interrupt"] = {
            "reason": "需要人工确认",
            "details": _serialize(interrupts)
        }

    return response

def _serialize(obj):
    """递归转换对象为可 JSON 序列化的格式"""
    if hasattr(obj, 'value'):
        return _serialize(obj.value)
    elif hasattr(obj, 'model_dump'):
        return obj.model_dump()
    elif isinstance(obj, (list, tuple)):
        return [_serialize(item) for item in obj]
    elif isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    return obj




# 定义一个email处理agent，专门处理邮件相关的任务
class EmailAgent:

    def __init__(self):
        self.conn: aiosqlite.Connection = None
        self.checkpointer: BaseCheckpointSaver = None
        self.agent = None

    async def init(self):
        await self.init_checkpointer()
        logger.info("checkpointer 初始化完成 ....")
        await self.init_agent()
        logger.info("email agent 初始化完成 ....")

    async def init_checkpointer(self):
        # 建立连接
        os.makedirs("./db", exist_ok=True)
        self.conn = await aiosqlite.connect("./db/mail_fiend.db")
        logger.info("sqlite connection 完成 ....")
        # 初始化checkpointer
        self.checkpointer = AsyncSqliteSaver(conn = self.conn)
        # 自动建表
        await self.checkpointer.setup()

    async def close(self):
        await self.conn.close()
        logger.info("sqlite connection 关闭 ....")

    async def init_agent(self):
        self.agent = create_agent(
            model=model,
            tools=[authenticate, receive, send],
            state_schema=AuthenticatedState,
            checkpointer=self.checkpointer,
            middleware=[
                dynamic_tools_middleware,
                dynamic_prompt_middleware,
                HumanInTheLoopMiddleware(
                    interrupt_on={
                        "authenticate": False,
                        "receive": False,
                        "send": True,
                    }
                )
            ],
        )


    # ==================== SSE 流式响应 ====================
    async def generate_sse(self, thread_id: str, message: str, interrupt_decision: dict):
        """生成 SSE 事件流"""
        config = {
            "configurable": {
                "thread_id": thread_id
            }
        }

        # 使用 HumanMessage 封装用户消息
        messages = {"messages": [HumanMessage(content=message)]}
        # 判断是消息还是 command
        _input = messages
        if interrupt_decision:
            _input = Command(resume={
                "decisions": [interrupt_decision]
            })

        logger.info(f"调用agent，Input：{_input}")
        try:
            # 使用 astream_events 流式获取事件
            async for chunk in self.agent.astream(
                _input,
                config=config,
                stream_mode=["messages", "updates"],
                version="v2"
            ):
                event_type = chunk["type"]
                data = chunk["data"]

                # 1. messages - LLM 流式输出（token 级别）
                if event_type == "messages":
                    token, metadata = data
                    content = None
                    if isinstance(token, (AIMessage,ToolMessage)) and hasattr(token, "content"):
                        content = token.content

                    if content:
                        yield {
                            "event": "message",
                            "data": json.dumps(
                                {"type": "message", "content": content},
                                ensure_ascii=False
                            )
                        }

                # 2. updates - 节点完成的 state 更新
                elif event_type == "updates":
                    # logger.info("updates: %s", data)
                    # 2a. 中断事件
                    if "__interrupt__" in data:
                        interrupt_data = data['__interrupt__']
                        details = _serialize(interrupt_data)
                        yield {
                            "event": "interrupt",
                            "data": json.dumps(
                                {
                                    "type": "interrupt",
                                    "interrupt": {
                                        "reason": "需要人工确认",
                                        "details": details
                                    }
                                },
                                ensure_ascii=False, default=str
                            )
                        }

            # 无中断 → 流正常结束
            yield {
                "event": "done",
                "data": json.dumps({"type": "done", "content": "处理完成"}, ensure_ascii=False)
            }

        except Exception as e:
            logger.error(f"SSE 流中断: {e}", exc_info=True)
            yield {
                "event": "error",
                "data": json.dumps({"type": "error", "error": str(e)}, ensure_ascii=False)
            }

    async def get_messages(self, thread_id: str) -> dict:
        """获取会话历史，如果存在中断则返回中断信息"""
        logger.info(f"获取历史消息，thread_id: {thread_id}")

        config = {"configurable": {"thread_id": thread_id}}
        state = await self.agent.aget_state(config)
        if state is None or not state.values:
            return {"messages": []}

        messages = state.values.get("messages", [])

        # 转换消息格式
        result = []
        for msg in messages:
            if not msg.content:
                continue
            if isinstance(msg, HumanMessage):
                result.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage):
                result.append({"role": "assistant", "content": msg.content})

        response = {"messages": result}

        # 检查是否存在中断
        interrupts = None
        if hasattr(state, 'interrupts') and state.interrupts:
            interrupts = state.interrupts
        elif hasattr(state, 'tasks') and state.tasks:
            for task in state.tasks:
                if hasattr(task, 'interrupts') and task.interrupts:
                    interrupts = task.interrupts
                    break

        if interrupts:
            response["has_interrupt"] = True
            response["interrupt"] = {
                "reason": "需要人工确认",
                "details": _serialize(interrupts)
            }

        return response




email_agent = EmailAgent()

__all__ = ["email_agent"]


