"""LinkedIn URL separation and structured field extraction from posts and emails."""

from dataclasses import dataclass, field
import re
from typing import List, Optional
from urllib.parse import parse_qs, unquote, urlparse, urlunparse

from app.core.security import sanitize_untrusted_text

URL_REGEX = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)

LINKEDIN_POST_HOSTS = ("linkedin.com", "www.linkedin.com", "lnkd.in")
LINKEDIN_POST_PATH_MARKERS = ("/posts/", "/feed/update/", "/jobs/view/", "/pulse/")

IGNORED_EMAIL_TRACKING_PATTERNS = (
    "linkedin.com/comm/psettings",
    "linkedin.com/help",
    "linkedin.com/legal",
    "linkedin.com/psettings",
    "unsubscribe",
    "optout",
    "privacy",
)

KNOWN_SKILLS = [
    "Python", "Java", "C++", "C#", "Go", "Golang", "Rust", "JavaScript", "TypeScript",
    "React", "Next.js", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot",
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Docker", "Kubernetes", "AWS", "GCP", "Azure",
    "PyTorch", "TensorFlow", "Scikit-learn", "Machine Learning", "Deep Learning", "NLP", "LLM",
    "Data Structures", "Algorithms", "REST", "GraphQL", "SQL", "Git", "Linux",
]

KNOWN_LOCATIONS = [
    "Bengaluru", "Bangalore", "Hyderabad", "Pune", "Mumbai", "Chennai",
    "Gurugram", "Gurgaon", "Noida", "Delhi NCR", "New Delhi", "Delhi", "NCR",
    "Kolkata", "Ahmedabad", "Chandigarh", "Mohali", "Jaipur", "Indore",
    "Kochi", "Coimbatore", "Thiruvananthapuram", "Remote", "India",
    "San Francisco", "New York", "Seattle", "Austin", "London", "Dublin",
]


@dataclass
class ExtractedUrls:
    linkedin_post_urls: List[str] = field(default_factory=list)
    application_urls: List[str] = field(default_factory=list)
    all_urls: List[str] = field(default_factory=list)


def unwrap_redirect_url(url: str) -> str:
    """Unwrap LinkedIn redirect wrappers into their destination URL without making network calls."""
    cleaned = url.strip().rstrip(".,;:")
    parsed = urlparse(cleaned)
    if "linkedin.com" in parsed.netloc.lower() and (
        "/redir/redirect" in parsed.path or "/safety/go" in parsed.path
    ):
        qs = parse_qs(parsed.query)
        target = qs.get("url") or qs.get("target")
        if target and target[0]:
            return unquote(target[0]).strip()
    return cleaned


def canonicalize_url(url: str) -> str:
    """Remove tracking query params (utm_*, lipi, trk) while preserving job identity."""
    unwrapped = unwrap_redirect_url(url)
    parsed = urlparse(unwrapped)
    qs = parse_qs(parsed.query, keep_blank_values=False)
    filtered_items = [
        f"{k}={v[0]}"
        for k, v in sorted(qs.items())
        if not k.lower().startswith("utm_")
        and k.lower() not in {"lipi", "trk", "trkinfo", "midtoken", "midsig", "otpToken"}
    ]
    new_query = "&".join(filtered_items)
    return urlunparse((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), "", new_query, ""))


def extract_and_classify_urls(text: str, extra_links: Optional[List[str]] = None) -> ExtractedUrls:
    """Extract URLs from text and HTML links, separating LinkedIn post URLs from application URLs."""
    candidates: List[str] = []
    if text:
        candidates.extend(URL_REGEX.findall(text))
    if extra_links:
        candidates.extend(extra_links)

    seen: set[str] = set()
    linkedin_posts: List[str] = []
    application_urls: List[str] = []
    all_urls: List[str] = []

    for raw in candidates:
        canonical = canonicalize_url(raw)
        if not canonical or canonical in seen:
            continue
        low = canonical.lower()
        if any(bad in low for bad in IGNORED_EMAIL_TRACKING_PATTERNS):
            continue
        seen.add(canonical)
        all_urls.append(canonical)

        parsed = urlparse(canonical)
        host = parsed.netloc.lower()
        path = parsed.path.lower()

        if any(host == h or host.endswith(f".{h}") for h in LINKEDIN_POST_HOSTS):
            if any(marker in path for marker in LINKEDIN_POST_PATH_MARKERS):
                linkedin_posts.append(canonical)
            elif "lnkd.in" in host:
                # Shortened LinkedIn link in posts usually points to an application form or external careers page
                application_urls.append(canonical)
        else:
            application_urls.append(canonical)

    return ExtractedUrls(
        linkedin_post_urls=linkedin_posts,
        application_urls=application_urls,
        all_urls=all_urls,
    )


def extract_recruiter_info(text: str, subject: str = "") -> tuple[Optional[str], Optional[str]]:
    """Extract recruiter/author name and designation using pattern heuristics."""
    combined = f"{subject}\n{text}"
    # Pattern: "John Doe (Tech Recruiter at Acme)" or "Posted by Jane Smith, Senior Talent Acquisition at Flipkart"
    m = re.search(
        r"(?:posted by|shared by|from)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s*[,\(\-–]\s*([^\n\)\]]{3,70})",
        combined,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip(), m.group(2).strip(" -–,")

    # Pattern: "Jane Smith, Recruiter at Company"
    m2 = re.search(
        r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s*,\s*((?:Technical\s+|Senior\s+|Lead\s+)?(?:Recruiter|Talent Acquisition|Hiring Manager|Engineering Manager|Founder|Co-Founder|HR)[^\n\.]{0,50})",
        combined,
    )
    if m2:
        return m2.group(1).strip(), m2.group(2).strip()

    return None, None


def extract_company_name(text: str, subject: str = "") -> Optional[str]:
    """Heuristically extract company name from LinkedIn announcement or subject."""
    combined = sanitize_untrusted_text(f"{subject}\n{text}", max_length=4000)
    patterns = [
        r"\bat\s+([A-Z][A-Za-z0-9&.\- ]{1,40}?)(?:\s+(?:is|are|for|in|as|,|\.|\!|\|)|$)",
        r"([A-Z][A-Za-z0-9&.\-]{1,30})\s+is\s+(?:actively\s+)?hiring",
        r"join\s+([A-Z][A-Za-z0-9&.\-]{1,30})(?:\s+as|\s+team|\!|\.)",
    ]
    blacklist = {"We", "Our", "Team", "Hiring", "LinkedIn", "Software", "Engineering", "Applications", "Remote"}
    for pat in patterns:
        m = re.search(pat, combined)
        if m:
            candidate = m.group(1).strip(" .,-|:")
            if candidate and candidate.split()[0] not in blacklist and len(candidate) >= 2:
                return candidate
    return None


def extract_skills(text: str) -> List[str]:
    """Match known software engineering skills in text."""
    low = text.lower()
    found: List[str] = []
    for skill in KNOWN_SKILLS:
        pattern = r"(?<![a-z0-9])" + re.escape(skill.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, low):
            found.append(skill)
    return found


def extract_location(text: str) -> Optional[str]:
    """Extract city/remote location if present."""
    for loc in KNOWN_LOCATIONS:
        if re.search(r"\b" + re.escape(loc) + r"\b", text, re.IGNORECASE):
            low = loc.lower()
            if low == "bangalore":
                return "Bengaluru"
            if low == "gurgaon":
                return "Gurugram"
            return loc
    return None


def extract_graduation_batches(text: str) -> List[str]:
    """Extract eligible graduation batch years (e.g., 2025, 2026, 2027, 2028)."""
    batches: List[str] = []
    # Match years in context of batch/grad/class/passout/graduates
    for m in re.finditer(
        r"(?:batch(?:es)?(?:\s+of)?|graduat(?:es?|ing)|class\s+of|passout|students?\s+from|202[4-9]\s*(?:/|,|&|and)?)\s*(202[4-9])",
        text,
        re.IGNORECASE,
    ):
        yr = m.group(1)
        if yr not in batches:
            batches.append(yr)
    for m in re.finditer(r"\b(202[4-9])\s+(?:batch|graduates?|grads?|passouts?)\b", text, re.IGNORECASE):
        yr = m.group(1)
        if yr not in batches:
            batches.append(yr)
    return sorted(batches)
