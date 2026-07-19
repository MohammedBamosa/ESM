import enum
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.core.database import Base

class NotificationType(str, enum.Enum):
    SUCCESS = "Success"
    WARNING = "Warning"
    ERROR = "Error"
    INFORMATION = "Information"
    APPROVAL = "Approval"
    ASSIGNMENT = "Assignment"

class Notification(Base):
    __tablename__ = "notifications"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String, nullable=False)
    message = Column(String, nullable=False)
    notification_type = Column(String, default=NotificationType.INFORMATION.value, nullable=False)
    related_ticket_id = Column(Integer, ForeignKey("tickets.id"), nullable=True)
    is_read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    read_at = Column(DateTime, nullable=True)
    
    # العلاقات (Relationships)
    user = relationship("User", foreign_keys=[user_id])
    related_ticket = relationship("Ticket", foreign_keys=[related_ticket_id])

class NotificationSettings(Base):
    __tablename__ = "notification_settings"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    browser_notifications = Column(Boolean, default=True, nullable=False)
    in_app_notifications = Column(Boolean, default=True, nullable=False)
    sound_notifications = Column(Boolean, default=True, nullable=False)
    email_notifications = Column(Boolean, default=False, nullable=False)
    sms_notifications = Column(Boolean, default=False, nullable=False)
    whatsapp_notifications = Column(Boolean, default=False, nullable=False)
    
    # العلاقات (Relationships)
    user = relationship("User", foreign_keys=[user_id])
