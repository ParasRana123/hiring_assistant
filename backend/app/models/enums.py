"""Domain enums for Hiring Radar."""

from enum import Enum


class OpportunityCategory(str, Enum):
    INTERNSHIP = "INTERNSHIP"
    FRESHER_FULLTIME = "FRESHER_FULLTIME"
    EXCLUDED = "EXCLUDED"
    UNKNOWN = "UNKNOWN"


class EligibilityDecision(str, Enum):
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class WorkMode(str, Enum):
    REMOTE = "REMOTE"
    HYBRID = "HYBRID"
    ONSITE = "ONSITE"
    UNKNOWN = "UNKNOWN"


class SourceType(str, Enum):
    LINKEDIN_GMAIL = "LINKEDIN_GMAIL"
    LINKEDIN_MANUAL = "LINKEDIN_MANUAL"
    LINKEDIN_IMPORT = "LINKEDIN_IMPORT"
    ATS_GREENHOUSE = "ATS_GREENHOUSE"
    ATS_LEVER = "ATS_LEVER"
    ATS_ASHBY = "ATS_ASHBY"
    ATS_WORKDAY = "ATS_WORKDAY"
    ATS_KEKA = "ATS_KEKA"
    CAREER_PAGE = "CAREER_PAGE"
    RSS_FEED = "RSS_FEED"
    OTHER = "OTHER"


class VerificationStatus(str, Enum):
    VERIFIED_ACTIVE = "VERIFIED_ACTIVE"
    CLOSED_OR_EXPIRED = "CLOSED_OR_EXPIRED"
    UNREACHABLE = "UNREACHABLE"
    UNVERIFIED = "UNVERIFIED"


class NotificationChannel(str, Enum):
    TELEGRAM = "TELEGRAM"
    EMAIL = "EMAIL"


class NotificationStatus(str, Enum):
    SENT = "SENT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    RETRYING = "RETRYING"
