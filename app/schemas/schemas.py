from pydantic import BaseModel, EmailStr, Field, field_validator
from app.core.validators import normalize_and_validate_email, normalize_and_validate_phone
from typing import Optional, List, Dict, Any
from datetime import datetime, date
from uuid import UUID

# Auth & User Schemas
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    email_valid: bool = True
    password_valid: bool = True
    user: Optional[Dict[str, Any]] = None
    message: Optional[str] = "Authentication successful"

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str = "builder_admin"
    tenant_name: Optional[str] = "My Real Estate Builder"

class UserResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    tenant_name: Optional[str] = None
    name: str
    email: EmailStr
    role: str
    password_hash: Optional[str] = None
    avatar_url: Optional[str] = None
    last_login: Optional[datetime] = None

    class Config:
        from_attributes = True


class ForgotPasswordSchema(BaseModel):
    email: EmailStr

class ResetPasswordSchema(BaseModel):
    email: EmailStr
    otp_code: str
    new_password: str

# Tenant Schema
class TenantResponse(BaseModel):
    id: UUID
    name: str
    logo_url: Optional[str] = None
    plan: str
    status: str
    total_projects: int
    total_leads: int
    monthly_conversations: int
    max_conversations: int

    class Config:
        from_attributes = True

# Project Schemas
class ProjectCreate(BaseModel):
    name: str
    tagline: Optional[str] = None
    location: Optional[str] = "Prime Location"
    city: Optional[str] = "Metropolitan City"
    rera_id: Optional[str] = None
    status: Optional[str] = "Under Construction"
    total_units: Optional[int] = 0
    available_units: Optional[int] = 0
    price_range_str: Optional[str] = None
    min_price_lakhs: Optional[float] = 0.0
    max_price_lakhs: Optional[float] = 0.0
    possession_date: Optional[Any] = None
    amenities: Optional[List[str]] = []
    nearby_highlights: Optional[Dict[str, Any]] = None
    banks: Optional[List[str]] = []
    property_type: Optional[str] = None
    characteristics: Optional[Dict[str, Any]] = None
    gallery_images: Optional[List[str]] = []

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    tagline: Optional[str] = None
    location: Optional[str] = None
    city: Optional[str] = None
    rera_id: Optional[str] = None
    status: Optional[str] = None
    total_units: Optional[int] = None
    available_units: Optional[int] = None
    price_range_str: Optional[str] = None
    min_price_lakhs: Optional[float] = None
    max_price_lakhs: Optional[float] = None
    possession_date: Optional[Any] = None
    amenities: Optional[List[str]] = None
    nearby_highlights: Optional[Dict[str, Any]] = None
    banks: Optional[List[str]] = None

class ProjectResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    tagline: Optional[str] = None
    location: str
    city: str
    rera_id: Optional[str] = None
    status: Optional[str] = "Under Construction"
    total_units: Optional[int] = 0
    available_units: Optional[int] = 0
    price_range_str: Optional[str] = None
    min_price_lakhs: Optional[float] = 0.0
    max_price_lakhs: Optional[float] = 0.0
    possession_date: Optional[Any] = None
    amenities: Optional[List[str]] = []
    nearby_highlights: Optional[Dict[str, Any]] = None
    banks: Optional[List[str]] = []
    gallery_images: Optional[List[str]] = []
    property_type: Optional[str] = None
    characteristics: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True

# Flat Schemas
class FlatCreate(BaseModel):
    project_id: UUID
    unit_number: str
    tower: str
    floor: int
    config: str
    area_sq_ft: float
    price_lakhs: float
    facing: Optional[str] = "East"

class FlatUpdate(BaseModel):
    unit_number: Optional[str] = None
    tower: Optional[str] = None
    floor: Optional[int] = None
    config: Optional[str] = None
    area_sq_ft: Optional[float] = None
    price_lakhs: Optional[float] = None
    facing: Optional[str] = None
    status: Optional[str] = None

class FlatResponse(BaseModel):
    id: UUID
    project_id: UUID
    unit_number: str
    tower: str
    floor: int
    config: str
    area_sq_ft: float
    price_lakhs: float
    facing: Optional[str] = None
    status: Optional[str] = "Available"

    class Config:
        from_attributes = True

# Lead Schemas
class LeadCreate(BaseModel):
    name: str
    phone: str
    email: Optional[EmailStr] = None
    project_id: Optional[UUID] = None
    preferred_config: Optional[str] = None
    budget_lakhs: Optional[float] = None
    source: Optional[str] = "AI Web Widget"

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        return normalize_and_validate_phone(v, required=True, field_name="Lead phone number") or v

class LeadResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    phone: str
    email: Optional[str] = None
    lead_score: Optional[str] = "WARM"
    score_reason: Optional[str] = None
    source: Optional[str] = "AI Web Widget"
    status: Optional[str] = "New"
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True

# Sales Executive Schemas
class SalesExecCreate(BaseModel):
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = "Senior Executive"
    avatar_url: Optional[str] = None
    deals_closed: Optional[int] = 0
    sales_revenue_cr: Optional[float] = 0.0
    conversion_rate: Optional[str] = "85%"
    avg_response_time: Optional[str] = "2 mins"
    badge: Optional[str] = "🏆 Sales Specialist"

    @field_validator("email")
    @classmethod
    def check_exec_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_email(v, required=False, field_name="Sales executive email")

    @field_validator("phone")
    @classmethod
    def check_exec_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_and_validate_phone(v, required=False, field_name="Sales executive phone")

class SalesExecResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    role: Optional[str] = "Senior Executive"
    avatar_url: Optional[str] = None
    deals_closed: Optional[int] = 0
    sales_revenue_cr: Optional[float] = 0.0
    conversion_rate: Optional[str] = "85%"
    avg_response_time: Optional[str] = "2 mins"
    badge: Optional[str] = None

    class Config:
        from_attributes = True

# Notification Schemas
class NotificationCreate(BaseModel):
    title: str
    message: str
    type: str = "system_auth"
    target_id: Optional[str] = None
    link_path: Optional[str] = None
    metadata_json: Optional[Dict[str, Any]] = None

class NotificationResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    title: str
    message: str
    type: str
    read: bool
    target_id: Optional[str] = None
    link_path: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True



