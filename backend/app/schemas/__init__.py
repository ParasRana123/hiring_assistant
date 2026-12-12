"""Pydantic schemas for Hiring Radar API contracts."""

from datetime import datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field, HttpUrl

from app.models.enums import (
    EligibilityDecision,
    OpportunityCategory,
    SourceType,
    VerificationStatus,
    WorkMode,
)


class HealthStatusResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    database_connected: bool
    redis_connected: bool
    ollama_reachable: bool
    timestamp: datetime


class ExtractedOpportunityPayload(BaseModel):
    """Structured opportunity payload returned by AI/rule extractor."""

    company_name: Optional[str] = None
    recruiter_name: Optional[str] = None
    recruiter_designation: Optional[str] = None
    job_title: Optional[str] = None
    job_category: OpportunityCategory = OpportunityCategory.UNKNOWN
    experience_min_years: Optional[float] = None
    experience_max_years: Optional[float] = None
    experience_text: Optional[str] = None
    eligible_graduation_batches: List[str] = Field(default_factory=list)
    required_skills: List[str] = Field(default_factory=list)
    location: Optional[str] = None
    work_mode: WorkMode = WorkMode.UNKNOWN
    application_deadline: Optional[datetime] = None
    application_url: Optional[str] = None
    original_linkedin_post_url: Optional[str] = None
    is_hiring_announcement: bool = False
    is_fresher_or_grad_explicit: bool = False
    is_non_technical: bool = False
    raw_summary: Optional[str] = None


class EligibilityEvaluationResult(BaseModel):
    decision: EligibilityDecision
    category: OpportunityCategory
    relevance_score: int = Field(ge=0, le=100)
    reason: str
    rule_triggers: List[str] = Field(default_factory=list)
    llm_model: Optional[str] = None
    raw_llm_output: Optional[dict[str, Any]] = None


class OpportunitySourceOut(BaseModel):
    id: int
    source_type: str
    external_job_id: Optional[str] = None
    source_url: Optional[str] = None
    first_seen_at: datetime
    last_seen_at: datetime

    model_config = {"from_attributes": True}


class OpportunityOut(BaseModel):
    id: int
    company_name: str
    title: str
    category: str
    eligibility_decision: str
    eligibility_reason: Optional[str] = None
    relevance_score: int
    experience_min_years: Optional[float] = None
    experience_max_years: Optional[float] = None
    experience_text: Optional[str] = None
    graduation_batches: List[str] = Field(default_factory=list)
    required_skills: List[str] = Field(default_factory=list)
    location: Optional[str] = None
    work_mode: str
    description: Optional[str] = None
    primary_source: str
    application_url: Optional[str] = None
    original_linkedin_post_url: Optional[str] = None
    verification_status: str
    verification_http_status: Optional[int] = None
    verification_note: Optional[str] = None
    is_active: bool
    is_saved: bool
    published_at: Optional[datetime] = None
    first_detected_at: datetime
    last_seen_at: datetime
    application_deadline: Optional[datetime] = None
    last_verified_at: Optional[datetime] = None
    notification_sent_at: Optional[datetime] = None
    sources: List[OpportunitySourceOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class LinkedInManualIngestRequest(BaseModel):
    post_url: Optional[str] = None
    application_url: Optional[str] = None
    post_content: str = Field(..., min_length=10)
    company_name: Optional[str] = None
    recruiter_name: Optional[str] = None
    recruiter_designation: Optional[str] = None
    published_at: Optional[datetime] = None


class LinkedInImportItem(BaseModel):
    post_url: Optional[str] = None
    application_url: Optional[str] = None
    post_content: str = Field(..., min_length=5)
    company_name: Optional[str] = None
    recruiter_name: Optional[str] = None
    recruiter_designation: Optional[str] = None
    source_label: Optional[str] = "linkedin_export"


class LinkedInPostOut(BaseModel):
    id: int
    opportunity_id: Optional[int] = None
    post_url: Optional[str] = None
    application_url: Optional[str] = None
    post_content: str
    ingestion_channel: str
    detected_at: datetime
    recruiter_name: Optional[str] = None
    recruiter_designation: Optional[str] = None
    company_name: Optional[str] = None
    job_title: Optional[str] = None
    category: Optional[str] = None
    eligibility_decision: Optional[str] = None
    eligibility_reason: Optional[str] = None
    relevance_score: Optional[int] = None


class WatchlistCreateRequest(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=255)
    industry_group: Optional[str] = None
    priority: int = Field(default=5, ge=1, le=10)
    career_page_url: Optional[str] = None
    ats_provider: Optional[str] = None  # greenhouse | lever | ashby | career_page
    ats_board_token: Optional[str] = None
    notes: Optional[str] = None


class WatchlistUpdateRequest(BaseModel):
    priority: Optional[int] = Field(default=None, ge=1, le=10)
    industry_group: Optional[str] = None
    is_active: Optional[bool] = None
    career_page_url: Optional[str] = None
    ats_provider: Optional[str] = None
    ats_board_token: Optional[str] = None
    notes: Optional[str] = None


class WatchlistItemOut(BaseModel):
    id: int
    company_id: int
    company_name: str
    company_slug: str
    industry_group: Optional[str] = None
    priority: int
    is_active: bool
    career_page_url: Optional[str] = None
    ats_provider: Optional[str] = None
    ats_board_token: Optional[str] = None
    notes: Optional[str] = None
    open_opportunities_count: int = 0
    last_checked_at: Optional[datetime] = None
    created_at: datetime


class SettingsUpdateRequest(BaseModel):
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    telegram_enabled: Optional[bool] = None
    email_notifications_enabled: Optional[bool] = None
    notification_email_to: Optional[str] = None
    preferred_locations: Optional[List[str]] = None
    preferred_batches: Optional[List[str]] = None
    preferred_technologies: Optional[List[str]] = None
    ats_poll_interval_seconds: Optional[int] = Field(default=None, ge=60, le=86400)
    career_poll_interval_seconds: Optional[int] = Field(default=None, ge=60, le=86400)
    gmail_poll_interval_seconds: Optional[int] = Field(default=None, ge=30, le=86400)


class SettingsOut(BaseModel):
    telegram_configured: bool
    telegram_chat_id: Optional[str] = None
    telegram_enabled: bool
    gmail_connected: bool
    gmail_account_email: Optional[str] = None
    email_notifications_enabled: bool
    notification_email_to: Optional[str] = None
    preferred_locations: List[str]
    preferred_batches: List[str]
    preferred_technologies: List[str]
    ats_poll_interval_seconds: int
    career_poll_interval_seconds: int
    gmail_poll_interval_seconds: int


class DashboardSummaryOut(BaseModel):
    total_eligible_opportunities: int
    new_opportunities_today: int
    internship_opportunities: int
    fresher_fulltime_opportunities: int
    needs_review_count: int
    linkedin_announcements_count: int
    companies_currently_hiring: int
    approaching_deadlines_count: int
    monitoring_active_sources: int
    monitoring_failing_sources: int


class SourceStatusOut(BaseModel):
    source_name: str
    source_type: str
    is_enabled: bool
    poll_interval_seconds: int
    last_successful_poll_at: Optional[datetime] = None
    last_detected_opportunity_at: Optional[datetime] = None
    consecutive_failures: int
    total_failures: int
    last_error: Optional[str] = None
    last_latency_ms: Optional[int] = None

    model_config = {"from_attributes": True}
