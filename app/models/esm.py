import enum
from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, DateTime, func
from sqlalchemy.orm import relationship
from app.core.database import Base

class Service(Base):
    __tablename__ = "services"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    icon = Column(String, default="bi-gear", nullable=False)
    
    request_types = relationship("RequestType", back_populates="service", cascade="all, delete-orphan")
    tickets = relationship("Ticket", back_populates="service")

class RequestType(Base):
    __tablename__ = "request_types"
    
    id = Column(Integer, primary_key=True, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    workflow_id = Column(Integer, ForeignKey("workflows.id"), nullable=True)
    approval_required = Column(Boolean, default=False, nullable=False)
    approval_levels = Column(Integer, default=1, nullable=False)
    
    service = relationship("Service", back_populates="request_types")
    workflow = relationship("Workflow", back_populates="request_types")
    fields = relationship("FormField", back_populates="request_type", cascade="all, delete-orphan")
    approval_rules = relationship("ApprovalRule", back_populates="request_type", cascade="all, delete-orphan")
    tickets = relationship("Ticket", back_populates="request_type")

class FormField(Base):
    __tablename__ = "form_fields"
    
    id = Column(Integer, primary_key=True, index=True)
    request_type_id = Column(Integer, ForeignKey("request_types.id"), nullable=False)
    name = Column(String, nullable=False)  # system name e.g. "device_model"
    label = Column(String, nullable=False)  # Arabic label e.g. "موديل الجهاز"
    field_type = Column(String, nullable=False)  # text, number, date, dropdown, multiselect, checkbox, radio, file, richtext, yesno, userpicker, departmentpicker
    is_required = Column(Boolean, default=False, nullable=False)
    default_value = Column(String, nullable=True)
    options = Column(String, nullable=True)  # JSON or comma-separated options
    placeholder = Column(String, nullable=True)
    help_text = Column(String, nullable=True)
    field_order = Column(Integer, default=0, nullable=False)
    conditional_visibility = Column(String, nullable=True)  # JSON logic rule
    
    request_type = relationship("RequestType", back_populates="fields")

class Workflow(Base):
    __tablename__ = "workflows"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    
    request_types = relationship("RequestType", back_populates="workflow")
    stages = relationship("WorkflowStage", back_populates="workflow", cascade="all, delete-orphan", order_by="WorkflowStage.stage_order.asc()")

class WorkflowStage(Base):
    __tablename__ = "workflow_stages"
    
    id = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("workflows.id"), nullable=False)
    name = Column(String, nullable=False)  # Arabic display name e.g. "قيد التنفيذ"
    status_value = Column(String, nullable=False)  # English status key e.g. "In Progress"
    stage_order = Column(Integer, default=0, nullable=False)
    
    workflow = relationship("Workflow", back_populates="stages")
    tickets = relationship("Ticket", back_populates="current_stage")

class ApprovalRule(Base):
    __tablename__ = "approval_rules"
    
    id = Column(Integer, primary_key=True, index=True)
    request_type_id = Column(Integer, ForeignKey("request_types.id"), nullable=False)
    level_number = Column(Integer, nullable=False, default=1)
    approver_role = Column(String, nullable=False)  # "Manager", "Dept Head", "Admin", "Specific User"
    specific_approver_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_parallel = Column(Boolean, default=False, nullable=False)  # if multiple approvers, parallel/sequential
    
    request_type = relationship("RequestType", back_populates="approval_rules")
    specific_approver = relationship("User", foreign_keys=[specific_approver_id])

class AssignmentRule(Base):
    __tablename__ = "assignment_rules"
    
    id = Column(Integer, primary_key=True, index=True)
    service_id = Column(Integer, ForeignKey("services.id"), nullable=True)
    request_type_id = Column(Integer, ForeignKey("request_types.id"), nullable=True)
    department = Column(String, nullable=True)
    priority = Column(String, nullable=True)
    assigned_to_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    service = relationship("Service")
    request_type = relationship("RequestType")
    assigned_to = relationship("User", foreign_keys=[assigned_to_id])

class RolePermission(Base):
    __tablename__ = "role_permissions"
    
    id = Column(Integer, primary_key=True, index=True)
    role = Column(String, nullable=False, index=True)  # UserRole value
    resource = Column(String, nullable=False)  # "services", "request_types", "workflows", "forms", "reports", "admin"
    can_read = Column(Boolean, default=False, nullable=False)
    can_write = Column(Boolean, default=False, nullable=False)
    can_delete = Column(Boolean, default=False, nullable=False)
