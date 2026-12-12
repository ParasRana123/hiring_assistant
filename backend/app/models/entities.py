"""SQLAlchemy ORM models covering all Hiring Radar entities."""

from datetime import datetime
from typing import Any, List, Optional
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.models.enums import (
    EligibilityDecision,
    NotificationChannel,
    NotificationStatus,
    OpportunityCategory,
    SourceType,
    VerificationStatus,
    WorkMode,
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, default="operator@local")
    full_name: Mapped[str] = mapped_column(String(255), nullable=False, default="Hiring Radar Operator")
    telegram_bot_token_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    telegram_chat_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    telegram_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    email_notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    notification_email_to: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    preferred_locations: Mapped[List[str]] = mapped_column(JSON, default=list)
    preferred_batches: Mapped[List[str]] = mapped_column(JSON, default=lambda: ["2026", "2027"])
    preferred_technologies: Mapped[List[str]] = mapped_column(JSON, default=list)
    ats_poll_interval_seconds: Mapped[int] = mapped_column(Integer, default=300)
    career_poll_interval_seconds: Mapped[int] = mapped_column(Integer, default=900)
    gmail_poll_interval_seconds: Mapped[int] = mapped_column(Integer, default=120)
    instant_alerts_only_for_accept: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    oauth_tokens: Mapped[List["OAuthToken"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    saved_opportunities: Mapped[List["SavedOpportunity"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="gmail")
    account_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    encrypted_token_payload: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[List[str]] = mapped_column(JSON, default=list)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user: Mapped["User"] = relationship(back_populates="oauth_tokens")


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    industry: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    website_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    career_page_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    ats_provider: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    ats_board_token: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_discovered_outside_watchlist: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    watchlist_entries: Mapped[List["CompanyWatchlist"]] = relationship(back_populates="company", cascade="all, delete-orphan")
    opportunities: Mapped[List["JobOpportunity"]] = relationship(back_populates="company")
    recruiters: Mapped[List["Recruiter"]] = relationship(back_populates="company")


class CompanyWatchlist(Base):
    __tablename__ = "company_watchlists"
    __table_args__ = (UniqueConstraint("company_id", name="uq_watchlist_company"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=5)  # 1 (highest) - 10
    industry_group: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    company: Mapped["Company"] = relationship(back_populates="watchlist_entries")


class Recruiter(Base):
    __tablename__ = "recruiters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    designation: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    profile_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    company: Mapped[Optional["Company"]] = relationship(back_populates="recruiters")
    linkedin_posts: Mapped[List["LinkedInPost"]] = relationship(back_populates="recruiter")


class JobOpportunity(Base):
    __tablename__ = "job_opportunities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    normalized_title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), default=OpportunityCategory.UNKNOWN.value, index=True)
    eligibility_decision: Mapped[str] = mapped_column(
        String(32), default=EligibilityDecision.NEEDS_REVIEW.value, index=True
    )
    eligibility_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    relevance_score: Mapped[int] = mapped_column(Integer, default=0, index=True)

    experience_min_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    experience_max_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    experience_text: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    graduation_batches: Mapped[List[str]] = mapped_column(JSON, default=list)
    required_skills: Mapped[List[str]] = mapped_column(JSON, default=list)

    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    work_mode: Mapped[str] = mapped_column(String(32), default=WorkMode.UNKNOWN.value)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    primary_source: Mapped[str] = mapped_column(String(64), default=SourceType.OTHER.value, index=True)
    application_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    original_linkedin_post_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)

    dedup_fingerprint: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    verification_status: Mapped[str] = mapped_column(
        String(64), default=VerificationStatus.UNVERIFIED.value, index=True
    )
    verification_http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    verification_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    is_saved: Mapped[bool] = mapped_column(Boolean, default=False)

    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    application_deadline: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notification_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    company: Mapped[Optional["Company"]] = relationship(back_populates="opportunities")
    sources: Mapped[List["JobSource"]] = relationship(back_populates="opportunity", cascade="all, delete-orphan")
    linkedin_posts: Mapped[List["LinkedInPost"]] = relationship(back_populates="opportunity", cascade="all, delete-orphan")
    classifications: Mapped[List["EligibilityClassification"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    experience_requirement: Mapped[Optional["ExperienceRequirement"]] = relationship(
        back_populates="opportunity", uselist=False, cascade="all, delete-orphan"
    )
    batch_eligibilities: Mapped[List["GraduationBatchEligibility"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    application_urls: Mapped[List["ApplicationUrl"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    notifications: Mapped[List["NotificationHistory"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )


class JobSource(Base):
    __tablename__ = "job_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    external_job_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    raw_content_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="sources")


class LinkedInPost(Base):
    __tablename__ = "linkedin_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=True
    )
    recruiter_id: Mapped[Optional[int]] = mapped_column(ForeignKey("recruiters.id", ondelete="SET NULL"), nullable=True)
    post_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True, index=True)
    application_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    post_content: Mapped[str] = mapped_column(Text, nullable=False)
    ingestion_channel: Mapped[str] = mapped_column(String(64), nullable=False, default="gmail_notification")
    email_message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    opportunity: Mapped[Optional["JobOpportunity"]] = relationship(back_populates="linkedin_posts")
    recruiter: Mapped[Optional["Recruiter"]] = relationship(back_populates="linkedin_posts")


class EmailNotification(Base):
    __tablename__ = "email_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gmail_message_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    sender: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(1024), nullable=False)
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_linkedin_hiring_related: Mapped[bool] = mapped_column(Boolean, default=False)
    email_category: Mapped[str] = mapped_column(String(64), default="unknown")
    extracted_linkedin_urls: Mapped[List[str]] = mapped_column(JSON, default=list)
    extracted_application_urls: Mapped[List[str]] = mapped_column(JSON, default=list)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EligibilityClassification(Base):
    __tablename__ = "eligibility_classifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    relevance_score: Mapped[int] = mapped_column(Integer, default=0)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    rule_triggers: Mapped[List[str]] = mapped_column(JSON, default=list)
    llm_model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    raw_llm_output: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="classifications")


class ExperienceRequirement(Base):
    __tablename__ = "experience_requirements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("job_opportunities.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    min_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_fresher_explicit: Mapped[bool] = mapped_column(Boolean, default=False)
    is_internship: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_phrase: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="experience_requirement")


class GraduationBatchEligibility(Base):
    __tablename__ = "graduation_batch_eligibility"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    graduation_year: Mapped[str] = mapped_column(String(32), nullable=False)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="batch_eligibilities")


class ApplicationUrl(Base):
    __tablename__ = "application_urls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    url_type: Mapped[str] = mapped_column(String(64), default="application")  # application | linkedin_post | career_page
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="application_urls")


class NotificationHistory(Base):
    __tablename__ = "notification_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default=NotificationChannel.TELEGRAM.value)
    status: Mapped[str] = mapped_column(String(32), default=NotificationStatus.RETRYING.value)
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payload_preview: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    opportunity: Mapped["JobOpportunity"] = relationship(back_populates="notifications")


class SavedOpportunity(Base):
    __tablename__ = "saved_opportunities"
    __table_args__ = (UniqueConstraint("user_id", "opportunity_id", name="uq_user_saved_opportunity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("job_opportunities.id", ondelete="CASCADE"), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="saved_opportunities")


class MonitoringJob(Base):
    __tablename__ = "monitoring_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")  # running | success | failed
    items_scanned: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    items_accepted: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceMonitoringStatus(Base):
    __tablename__ = "source_monitoring_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    poll_interval_seconds: Mapped[int] = mapped_column(Integer, default=300)
    last_successful_poll_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_detected_opportunity_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    total_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AtsJobSnapshot(Base):
    __tablename__ = "ats_job_snapshots"
    __table_args__ = (UniqueConstraint("source_name", "external_job_id", name="uq_ats_snapshot_job"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    company_slug: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    external_job_id: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
