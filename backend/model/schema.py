from pydantic import BaseModel, Field
from typing import Optional, Any

class ChatMessage(BaseModel):
    message:Optional[str] = None
    image_url:Optional[str] = None
    thread_id:str
    interrupt_decision:Optional[dict[str,Any]] = Field(default=None, description="中断决策信息，包含type和message字段")
