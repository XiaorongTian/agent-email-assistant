from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse
from model.schema import ChatMessage
from agents.email_assistant import email_agent

router = APIRouter()


# @router.post("/chat/send", tags=["聊天"], response_class=EventSourceResponse)
# async def send_chat(request: ChatRequest):    
#     """发送聊天消息，使用 SSE 流式返回 Agent 响应。同时处理 HITL 中断决策。"""    
#     async for event in email_agent.generate_sse(        
#         request.thread_id, request.message or "", request.interrupt_decision ):        
#         yield ServerSentEvent(            
#             event=event.get("event"),           
#             raw_data=event.get("data")        
#         )

@router.post("/chat/send", tags=["聊天"])
async def send_chat(request: ChatMessage):
    """发送聊天消息，使用 SSE 流式返回 Agent 响应。同时处理 HITL 中断决策。"""
    return EventSourceResponse(email_agent.generate_sse(request.thread_id, request.message or "", request.interrupt_decision))