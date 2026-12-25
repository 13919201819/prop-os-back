import uuid
from datetime import datetime
from typing import Optional, List
from sqlalchemy import String, Integer, Numeric, Boolean, Text, DateTime, Date, ForeignKey, JSON, CheckConstraint, UniqueConstraint, Index, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID, JSONB
from app.db.base import Base

class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    logo_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    plan: Mapped[str] = mapped_column(String(50), default="Growth", nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="Active", nullable=False)
    total_projects: Mapped[int] = mapped_column(Integer, default=0)
    total_leads: Mapped[int] = mapped_column(Integer, default=0)
    monthly_conversations: Mapped[int] = mapped_column(Integer, default=0)
    max_conversations: Mapped[int] = mapped_column(Integer, default=5000)
    member_count: Mapped[int] = mapped_column(Integer, default=1)
    joined_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)

    users: Mapped[List["User"]] = relationship("User", back_populates="tenant", cascade="all, delete-orphan")
    projects: Mapped[List["Project"]] = relationship("Project", back_populates="tenant", cascade="all, delete-orphan")
    leads: Mapped[List["Lead"]] = relationship("Lead", back_populates="tenant", cascade="all, delete-orphan")
    documents: Mapped[List["Document"]] = relationship("Document", back_populates="tenant", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("idx_users_email", "email"),
        Index("idx_users_email_password", "email", "password_hash"),
        Index("idx_users_email_lower", text("lower(email)")),
        Index("idx_users_tenant_role_active", "tenant_id", "role", "is_active"),
        Index("idx_users_email_otp", "email", "otp_code"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False) # 'super_admin', 'builder_admin', 'sales_exec', 'buyer'
    avatar_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    otp_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    otp_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        Index("idx_projects_tenant_created", "tenant_id", "created_at"),
        Index("idx_projects_tenant_status", "tenant_id", "status"),
        Index("idx_projects_city_status", "city", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tagline: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    location: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    rera_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="Under Construction")
    total_units: Mapped[int] = mapped_column(Integer, default=0)
    available_units: Mapped[int] = mapped_column(Integer, default=0)
    price_range_str: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    min_price_lakhs: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    max_price_lakhs: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    possession_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    amenities: Mapped[dict] = mapped_column(JSONB, default=list)
    nearby_highlights: Mapped[dict] = mapped_column(JSONB, default=dict)
    banks: Mapped[dict] = mapped_column(JSONB, default=list)
    gallery_images: Mapped[dict] = mapped_column(JSONB, default=list)
    faqs: Mapped[dict] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="projects")
    flats: Mapped[List["Flat"]] = relationship("Flat", back_populates="project", cascade="all, delete-orphan")


class Flat(Base):
    __tablename__ = "flats"
    __table_args__ = (
        Index("idx_flats_tenant_proj_status", "tenant_id", "project_id", "status"),
        Index("idx_flats_project_config", "project_id", "config"),
        Index("idx_flats_config_price", "config", "price_lakhs"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_number: Mapped[str] = mapped_column(String(50), nullable=False)
    tower: Mapped[str] = mapped_column(String(50), nullable=False)
    floor: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[str] = mapped_column(String(50), nullable=False) # '1 BHK', '2 BHK', '3 BHK', etc.
    area_sq_ft: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    price_lakhs: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    facing: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    balconies: Mapped[int] = mapped_column(Integer, default=1)
    parking_spots: Mapped[int] = mapped_column(Integer, default=1)
    view_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    possession_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="Available") # 'Available', 'Reserved', 'Sold'
    floor_plan_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    images: Mapped[dict] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="flats")


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        Index("idx_leads_tenant_created_desc", "tenant_id", "created_at"),
        Index("idx_leads_tenant_status", "tenant_id", "status"),
        Index("idx_leads_tenant_score", "tenant_id", "lead_score"),
        Index("idx_leads_email_phone", "email", "phone"),
        Index("idx_leads_assigned_exec", "tenant_id", "assigned_sales_exec_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_sales_exec_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(50), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    budget_range_str: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    budget_lakhs: Mapped[Optional[float]] = mapped_column(Numeric(12, 2), nullable=True)
    preferred_config: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    timeline: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    loan_required: Mapped[bool] = mapped_column(Boolean, default=False)
    use_type: Mapped[str] = mapped_column(String(50), default="Self Use")
    visit_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    lead_score: Mapped[str] = mapped_column(String(20), default="WARM") # 'HOT', 'WARM', 'COLD'
    score_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(100), default="AI Web Widget")
    status: Mapped[str] = mapped_column(String(50), default="New") # 'New', 'Contacted', 'Site Visit Booked', etc.
    conversation_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="leads")


class SiteVisitBooking(Base):
    __tablename__ = "site_visit_bookings"
    __table_args__ = (
        Index("idx_site_visits_tenant_created", "tenant_id", "created_at"),
        Index("idx_site_visits_tenant_date", "tenant_id", "visit_date"),
        Index("idx_site_visits_exec_date", "assigned_sales_exec_id", "visit_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_sales_exec_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    buyer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    buyer_phone: Mapped[str] = mapped_column(String(50), nullable=False)
    buyer_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    visit_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    visit_time: Mapped[str] = mapped_column(String(50), nullable=False)
    visitors_count: Mapped[int] = mapped_column(Integer, default=1)
    preferred_config: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="Confirmed") # 'Confirmed', 'Completed', etc.
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class TenantSalesExecutive(Base):
    __tablename__ = "tenant_sales_executives"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Optional[str]] = mapped_column(String(100), default="Sales Executive")
    avatar_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    deals_closed: Mapped[int] = mapped_column(Integer, default=0)
    sales_revenue_cr: Mapped[float] = mapped_column(Numeric(12, 2), default=0.0)
    conversion_rate: Mapped[Optional[str]] = mapped_column(String(50), default="0%")
    avg_response_time: Mapped[Optional[str]] = mapped_column(String(50), default="2 mins")
    badge: Mapped[Optional[str]] = mapped_column(String(100), default="Active Executive")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"
    __table_args__ = (
        Index("idx_payment_transactions_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_no: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    plan_id: Mapped[str] = mapped_column(String(50), nullable=False) # 'starter', 'growth', 'enterprise'
    plan_name: Mapped[str] = mapped_column(String(100), nullable=False)
    region: Mapped[str] = mapped_column(String(50), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    base_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    payment_method: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING")
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_email: Mapped[str] = mapped_column(String(255), nullable=False)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    gstin: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    vat_no: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    gateway_transaction_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class Document(Base):
    __tablename__ = "project_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(100), default="Brochure")
    file_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_size_str: Mapped[str] = mapped_column(String(50), default="3.8 MB")
    vector_chunks_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(50), default="Indexed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="documents")
    chunks: Mapped[List["DocumentChunk"]] = relationship("DocumentChunk", back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "document_vector_chunks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("project_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")


class WidgetConfig(Base):
    __tablename__ = "widget_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    theme_color: Mapped[str] = mapped_column(String(50), default="brand")
    position: Mapped[str] = mapped_column(String(50), default="bottom-right")
    agent_name: Mapped[str] = mapped_column(String(255), default="PropSales AI")
    greeting_text: Mapped[str] = mapped_column(Text, default="Hello! Looking for your dream property?")
    primary_hex: Mapped[str] = mapped_column(String(20), default="#2563EB")
    enabled_features: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)


class WhatsAppConfig(Base):
    __tablename__ = "whatsapp_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    phone_number: Mapped[str] = mapped_column(String(50), default="+91 98765 00000")
    business_display_name: Mapped[str] = mapped_column(String(255), default="Prestige Grand Pinnacle Sales Concierge")
    welcome_message: Mapped[str] = mapped_column(Text, default="Welcome to Prestige Grand Pinnacle! 🏢 How can our WhatsApp Sales Concierge assist you today?")
    widget_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    widget_position: Mapped[str] = mapped_column(String(50), default="bottom-right")
    auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    meta_phone_number_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    meta_waba_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    meta_access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    webhook_verify_token: Mapped[str] = mapped_column(String(255), default="propsales_wa_verify_2026")
    prebuilt_messages: Mapped[dict] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notifications_tenant_read_created", "tenant_id", "read", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(String(50), default="system_auth", nullable=False)
    read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    target_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    link_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)


class StoredImage(Base):
    __tablename__ = "stored_images"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(50), default="general") # 'logo', 'sales_exec', 'project', 'flat_floorplan', 'general'
    entity_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), default="image/png")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    image_data: Mapped[str] = mapped_column(Text, nullable=False) # Base64 Data URI or raw bytes string
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)





