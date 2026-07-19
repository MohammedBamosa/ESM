from pydantic import BaseModel
from datetime import datetime
from typing import List, Optional

# المرفقات
class AttachmentResponse(BaseModel):
    id: int
    file_name: str
    file_type: str
    file_path: str

    class Config:
        from_attributes = True

# التعليقات
class CommentCreate(BaseModel):
    content: str

class CommentResponse(BaseModel):
    id: int
    ticket_id: int
    user_id: int
    content: str
    created_at: datetime

    class Config:
        from_attributes = True

# التذاكر
class TicketBase(BaseModel):
    title: str
    description: str
    ticket_type: str
    priority: str

class TicketCreate(TicketBase):
    pass

class TicketResponse(TicketBase):
    id: int
    status: str
    requires_approval: bool
    user_id: int
    created_at: datetime
    updated_at: datetime
    attachments: List[AttachmentResponse] = []
    comments: List[CommentResponse] = []

    class Config:
        from_attributes = True
