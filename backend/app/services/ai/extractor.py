"""Hybrid structured job extractor (Ollama LLM + deterministic rule parser)."""

import re
from typing import Any, Optional

from app.core.security import sanitize_untrusted_text
from app.models.enums import OpportunityCategory, WorkMode
from app.schemas import ExtractedOpportunityPayload
from app.services.ai.ollama_client import OllamaClient
from app.services.linkedin.extractor import (
    extract_and_classify_urls,
    extract_company_name,
    extract_graduation_batches,
    extract_location,
    extract_recruiter_info,
    extract_skills,
)

# Phrases indicating personal career updates (not hiring announcements)
PERSONAL_UPDATE_PATTERNS = [
    r"\bexcited to (?:share|announce) (?:that )?i(?:'ve| have)? join(?:ed|ing)\b",
    r"\bi(?:'m| am) thrilled to (?:join|start|announce my new)\b",
    r"\bhappy to share that i(?:'m| am) starting a new position\b",
    r"\bcompleted my internship at\b",
]

HIRING_INTENT_PATTERNS = [
    r"\b(?:we are|we're|team is|actively)?\s*hiring\b",
    r"\blooking for\s+(?:software|sde|intern|developers?|engineers?|freshers?|graduates?|talented|entry[- ]?level)\b",
    r"\bapplications?\s+(?:are\s+)?(?:now\s+)?open\b",
    r"\bapply\s+(?:now|here|using|via|at)\b",
    r"\bcan\s+apply\b",
    r"\bjob\s+alert\b",
    r"\bdm\s+me(?:\s+your\s+resume)?\b",
    r"\b(?:engineering|tech)\s+team\s+is\s+(?:expanding|growing)\b",
    r"\bnew grad(?:uate)?\s+opportunit",
    r"\binternship\s+opportunit",
    r"\bopenings?\b",
    r"\bjob description\b",
    r"\bresponsibilities\b",
    r"\bqualifications\b",
    r"\byears?\s+(?:of\s+)?experience\b",
    r"\bexperience\s+required\b",
]

TECH_ROLE_KEYWORDS = (
    "software", "sde", "developer", "engineer", "backend", "frontend",
    "full stack", "fullstack", "full-stack", "python", "java", "golang",
    "ai/ml", "ai / ml", "machine learning", "data science", "data engineer",
    "devops", "cloud", "platform engineer", "site reliability", "sre",
    "android", "ios", "mobile developer", "qa engineer", "sdet",
    "graduate engineer trainee", "associate engineer", "associate sde",
    "tech intern", "engineering intern", "web developer", "ml intern",
    "applied science", "security engineer", "analytics engineer", "data analyst",
)

_TECH_WORD_PATTERNS = [re.compile(r"\b" + re.escape(k) + r"s?\b", re.IGNORECASE) for k in TECH_ROLE_KEYWORDS]


def has_tech_keyword(text: str) -> bool:
    """Match technical role keywords using word boundaries to avoid false substrings (e.g. 'get')."""
    if not text:
        return False
    return any(pat.search(text) for pat in _TECH_WORD_PATTERNS)


NON_TECH_ROLE_KEYWORDS = (
    "sales", "marketing", "business development", "bdm", "bde",
    "human resources", "hr intern", "hr executive", "talent acquisition",
    "recruiter", "recruiting", "account executive", "account associate",
    "finance", "accounting", "chartered accountant", "internal audit",
    "legal", "counsel", "customer support", "customer success", "customer experience",
    "content writer", "content reviewer", "copywriter", "social media",
    "graphic design", "video editor", "operations executive", "operations associate",
    "inside sales", "field sales", "telecaller", "supply chain",
    "product communication", "user adoption", "people team", "kyc",
    "product manager", "steuerberater", "handelsvertreter",
)

SENIOR_TITLE_KEYWORDS = (
    "senior", "sr.", "sr ", "staff ", "principal", "tech lead", "team lead",
    "engineering manager", "director", "vp ", "vice president", "architect",
    "sde-2", "sde 2", "sde ii", "sde-3", "sde 3", "sde iii", "lead engineer",
    "engineer 2", "engineer-2", "engineer ii", "engineer 3", "engineer iii",
    "developer 2", "developer-2", "developer ii", "software engineer ii",
    "manager,", "head of engineering",
)

FRESHER_EXPLICIT_PATTERNS = [
    r"\bfresher(?:s)?\b",
    r"\brecent graduate(?:s)?\b",
    r"\bnew grad(?:uate)?(?:s)?\b",
    r"\buniversity graduate(?:s)?\b",
    r"\bcampus\s+(?:hiring|recruiting|graduates?)\b",
    r"\boff[- ]?campus\b",
    r"\bentry[- ]?level\b",
    r"\bgraduate\s+(?:software\s+)?engineer\s+program\b",
    r"\bgraduate\s+engineer\s+trainee\b",
    r"\b0\s*(?:-|–|to)\s*1\s*(?:years?|yrs?)\b",
    r"\b0\s*(?:years?|yrs?)\b",
    r"\bup\s+to\s+1\s*(?:year|yr)\b",
    r"\bfresh\s+graduates?\b",
]


def parse_experience_years(text: str) -> tuple[Optional[float], Optional[float], Optional[str]]:
    """
    Extract professional full-time experience min/max years while ignoring internship durations
    and graduation batch years.
    """
    cleaned = sanitize_untrusted_text(text, max_length=10000)

    # Remove internship duration phrases like "6 months internship" or "2 years of college" before parsing YOE
    masked = re.sub(
        r"\b\d+\s*(?:-|–|to)?\s*\d*\s*(?:months?|mos?)\s+(?:internship|intern|duration|program)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )

    # Range: "2-5 years", "0 - 1 years", "1 to 3 yrs"
    range_match = re.search(
        r"\b(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)(?:\s+of\s+(?:relevant\s+|professional\s+|industry\s+)?experience)?\b",
        masked,
        re.IGNORECASE,
    )
    if range_match:
        lo = float(range_match.group(1))
        hi = float(range_match.group(2))
        if hi <= 25:
            return lo, hi, range_match.group(0).strip()

    # Minimum: "2+ years", "3+ yrs", "minimum 2 years", "at least 2 years"
    plus_match = re.search(
        r"(?:minimum|min\.?|at\s+least|requires?|requiring|with)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)(?:\s+of\s+(?:experience|exp))?\b",
        masked,
        re.IGNORECASE,
    )
    if plus_match:
        val = float(plus_match.group(1))
        if val <= 25:
            return val, None, plus_match.group(0).strip()

    # Up to N years: "up to 1 year", "upto 2 years"
    upto_match = re.search(
        r"\bup\s*to\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b",
        masked,
        re.IGNORECASE,
    )
    if upto_match:
        val = float(upto_match.group(1))
        if val <= 25:
            return 0.0, val, upto_match.group(0).strip()

    # Exact years with explicit experience context: "with 5 years of experience", "experience: 2 years", "1 year experience"
    exact_match = re.search(
        r"(?:with\s+|requires?\s+|requiring\s+|experience[:\s]+)?\b(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:(?:professional|relevant|industry|work|software|backend|frontend)\s+)*experience\b",
        masked,
        re.IGNORECASE,
    )
    if exact_match:
        val = float(exact_match.group(1))
        if val <= 25:
            return val, val, exact_match.group(0).strip()

    # Title/comma pattern: "Software Engineer, 2 years" or "Experience: 1 year"
    exp_label_match = re.search(
        r"(?:experience(?:\s+required)?[:,\s]+|[,(\-–]\s*)(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b",
        masked,
        re.IGNORECASE,
    )
    if exp_label_match:
        val = float(exp_label_match.group(1))
        if val <= 25:
            return val, val, exp_label_match.group(0).strip()

    if re.search(r"\b(?:freshers?|0\s*(?:years?|yrs?))\b", masked, re.IGNORECASE):
        return 0.0, 0.0, "0 years / Fresher"

    return None, None, None


def detect_work_mode(text: str, location: Optional[str] = None) -> WorkMode:
    low = f"{text} {location or ''}".lower()
    if re.search(r"\bhybrid\b", low):
        return WorkMode.HYBRID
    if re.search(r"\bremote\b|\bwork from home\b|\bwfh\b", low):
        return WorkMode.REMOTE
    if re.search(r"\bon[- ]?site\b|\bin[- ]?office\b", low):
        return WorkMode.ONSITE
    return WorkMode.UNKNOWN


def detect_job_title_from_text(text: str, title_hint: Optional[str] = None) -> Optional[str]:
    if title_hint and title_hint.strip():
        return title_hint.strip()[:300]

    patterns = [
        r"(?:hiring|looking for|opening for|role[:\s]+|position[:\s]+)\s+((?:Senior\s+|Junior\s+|Associate\s+|Graduate\s+|Entry[- ]Level\s+)?(?:Software\s+Development\s+Engineer|Software\s+Engineer|Software\s+Developer|SDE(?:\s*-\s*\d+)?|Backend\s+(?:Engineer|Developer)|Frontend\s+(?:Engineer|Developer)|Full[- ]Stack\s+(?:Engineer|Developer)|Python\s+Developer|Java\s+Developer|AI/ML\s+Intern|Machine\s+Learning\s+Intern|Data\s+Science\s+Intern|Data\s+Engineering\s+Intern|DevOps\s+Intern|Graduate\s+Engineer\s+Trainee|SDE\s+Intern)(?:s)?(?:\s+Intern)?)",
        r"\b((?:SDE|Software\s+(?:Development\s+)?Engineer|Backend\s+Developer|Frontend\s+Developer|Full[- ]?Stack\s+Developer|AI/ML|Machine\s+Learning|Data\s+Science|DevOps)\s+Intern(?:s)?)\b",
        r"\b(Graduate\s+(?:Software\s+)?Engineer(?:\s+Trainee)?|Associate\s+Software\s+Engineer|Junior\s+Software\s+Engineer)\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            title = m.group(1).strip(" .,-|:")
            # Singularize trailing 'Interns' -> 'Intern' or 'Engineers' -> 'Engineer'
            title = re.sub(r"\bInterns\b", "Intern", title, flags=re.IGNORECASE)
            title = re.sub(r"\bEngineers\b", "Engineer", title, flags=re.IGNORECASE)
            title = re.sub(r"\bDevelopers\b", "Developer", title, flags=re.IGNORECASE)
            return title
    return None


def _is_non_technical(title: Optional[str], text: str) -> bool:
    title_low = (title or "").lower()
    # Check title first; explicit non-tech titles like "Marketing Intern" or "Product Communication Intern" are excluded
    if any(k in title_low for k in NON_TECH_ROLE_KEYWORDS):
        return True
    if not has_tech_keyword(title_low):
        if any(k in text.lower() for k in NON_TECH_ROLE_KEYWORDS):
            return True
    return False


def _is_internship(title: Optional[str], text: str) -> bool:
    title_low = (title or "").lower()
    if re.search(r"\bintern(?:ship|s)?\b", title_low):
        return True
    if re.search(
        r"\b(?:hiring|looking for|applications?\s+open\s+for)\s+(?:[a-z/]+\s+){0,3}intern(?:s|ship)?\b",
        text,
        re.IGNORECASE,
    ):
        return True
    if re.search(r"\b(?:summer|winter|off[- ]?cycle)\s+internship\b", text, re.IGNORECASE):
        return True
    return False


async def extract_opportunity(
    raw_text: str,
    *,
    title_hint: Optional[str] = None,
    company_hint: Optional[str] = None,
    subject_hint: Optional[str] = None,
    post_url_hint: Optional[str] = None,
    application_url_hint: Optional[str] = None,
    recruiter_name_hint: Optional[str] = None,
    recruiter_designation_hint: Optional[str] = None,
    extra_links: Optional[list[str]] = None,
    ollama_client: Optional[OllamaClient] = None,
    source_is_structured_ats: bool = False,
) -> tuple[ExtractedOpportunityPayload, Optional[dict[str, Any]], Optional[str]]:
    """
    Extract structured opportunity details using local Ollama (when enabled/available)
    merged with deterministic extraction safeguards.
    """
    safe_text = sanitize_untrusted_text(raw_text, max_length=12000)
    combined_for_rules = f"{title_hint or ''}\n{subject_hint or ''}\n{safe_text}"

    # Skip slow LLM calls on structured ATS listings whose title is already clearly senior or non-technical
    title_low = (title_hint or "").lower()
    obviously_excluded_ats = source_is_structured_ats and (
        any(k in title_low for k in SENIOR_TITLE_KEYWORDS) or _is_non_technical(title_hint, safe_text[:400])
    )
    client = ollama_client or OllamaClient()
    llm_json = None
    if not obviously_excluded_ats:
        llm_json = await client.extract_job_json(
            raw_text=safe_text,
            title_hint=title_hint or "",
            company_hint=company_hint or "",
        )
    llm_model = client.model if llm_json else None

    # URL extraction
    urls = extract_and_classify_urls(safe_text, extra_links=extra_links)
    linkedin_url = post_url_hint or (urls.linkedin_post_urls[0] if urls.linkedin_post_urls else None)
    app_url = application_url_hint or (urls.application_urls[0] if urls.application_urls else None)
    if not app_url and llm_json and isinstance(llm_json.get("application_url"), str):
        app_url = llm_json["application_url"]

    # Recruiter & Company
    rec_name, rec_desig = extract_recruiter_info(safe_text, subject_hint or "")
    recruiter_name = recruiter_name_hint or (llm_json.get("recruiter_name") if llm_json else None) or rec_name
    recruiter_designation = (
        recruiter_designation_hint or (llm_json.get("recruiter_designation") if llm_json else None) or rec_desig
    )
    company_name = (
        company_hint
        or (llm_json.get("company_name") if llm_json else None)
        or extract_company_name(safe_text, subject_hint or "")
    )

    # Title
    job_title = detect_job_title_from_text(combined_for_rules, title_hint=title_hint)
    if not job_title and llm_json and isinstance(llm_json.get("job_title"), str):
        job_title = llm_json["job_title"].strip()

    # Personal announcement vs hiring announcement check
    is_personal_update = any(re.search(pat, combined_for_rules, re.IGNORECASE) for pat in PERSONAL_UPDATE_PATTERNS)
    has_hiring_intent = source_is_structured_ats or any(
        re.search(pat, combined_for_rules, re.IGNORECASE) for pat in HIRING_INTENT_PATTERNS
    )
    is_hiring = bool(has_hiring_intent and not is_personal_update)
    if llm_json and llm_json.get("is_hiring_announcement") is False and not source_is_structured_ats:
        is_hiring = False

    # Experience parsing (deterministic always checked; LLM only fills if deterministic found nothing)
    exp_min, exp_max, exp_text = parse_experience_years(combined_for_rules)
    if exp_min is None and exp_max is None and llm_json:
        llm_min = llm_json.get("experience_min_years")
        llm_max = llm_json.get("experience_max_years")
        if isinstance(llm_min, (int, float)):
            exp_min = float(llm_min)
        if isinstance(llm_max, (int, float)):
            exp_max = float(llm_max)
        if isinstance(llm_json.get("experience_text"), str):
            exp_text = llm_json["experience_text"]

    # Fresher/grad explicit signal
    is_fresher_explicit = any(re.search(pat, combined_for_rules, re.IGNORECASE) for pat in FRESHER_EXPLICIT_PATTERNS)
    if llm_json and llm_json.get("is_fresher_or_grad_explicit") is True:
        # Only trust LLM fresher flag if text actually contains supporting language or 0-1 YOE
        if is_fresher_explicit or (exp_max is not None and exp_max <= 1.0):
            is_fresher_explicit = True

    is_non_tech = _is_non_technical(job_title, combined_for_rules)
    if llm_json and llm_json.get("is_non_technical") is True and not has_tech_keyword(job_title or ""):
        is_non_tech = True

    # Category classification
    if is_non_tech:
        category = OpportunityCategory.EXCLUDED
    elif _is_internship(job_title, combined_for_rules):
        category = OpportunityCategory.INTERNSHIP
    elif has_tech_keyword(f"{job_title or ''} {combined_for_rules}"):
        category = OpportunityCategory.FRESHER_FULLTIME
    else:
        category = OpportunityCategory.UNKNOWN

    # Batches, skills, location, work mode
    batches = extract_graduation_batches(combined_for_rules)
    if not batches and llm_json and isinstance(llm_json.get("eligible_graduation_batches"), list):
        batches = [str(b) for b in llm_json["eligible_graduation_batches"] if re.match(r"^202\d$", str(b))]

    skills = extract_skills(combined_for_rules)
    if llm_json and isinstance(llm_json.get("required_skills"), list):
        for s in llm_json["required_skills"]:
            if isinstance(s, str) and s.strip() and s.strip() not in skills:
                skills.append(s.strip())

    location = extract_location(combined_for_rules)
    if not location and llm_json and isinstance(llm_json.get("location"), str):
        location = llm_json["location"].strip() or None

    work_mode = detect_work_mode(combined_for_rules, location)

    payload = ExtractedOpportunityPayload(
        company_name=company_name,
        recruiter_name=recruiter_name,
        recruiter_designation=recruiter_designation,
        job_title=job_title,
        job_category=category,
        experience_min_years=exp_min,
        experience_max_years=exp_max,
        experience_text=exp_text,
        eligible_graduation_batches=batches,
        required_skills=skills,
        location=location,
        work_mode=work_mode,
        application_url=app_url,
        original_linkedin_post_url=linkedin_url,
        is_hiring_announcement=is_hiring,
        is_fresher_or_grad_explicit=is_fresher_explicit,
        is_non_technical=is_non_tech,
        raw_summary=safe_text[:500],
    )
    return payload, llm_json, llm_model
