"""Company Watchlist management API routes."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import Response
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models.entities import Company, CompanyWatchlist, JobOpportunity
from app.models.enums import EligibilityDecision
from app.schemas import WatchlistCreateRequest, WatchlistItemOut, WatchlistUpdateRequest
from app.services.contact_enrichment import enrich_company_contacts, import_linkedin_connections_csv
from app.services.contacts_exporter import build_company_hr_contacts, render_contacts_csv
from app.services.dedup import slugify_company
from app.services.monitors.global_discovery import probe_company_ats_board

router = APIRouter(prefix="/api/v1/watchlist", tags=["watchlist"])

DEFAULT_SEED_COMPANIES = [
    # Indian Startups & Product Companies (Verified Live ATS)
    ("CLO Virtual Fashion", "3D Fashion Tech (Bengaluru/Global)", "lever", "clovirtualfashion", None),
    ("Groww", "Fintech (India)", "greenhouse", "groww", None),
    ("Meesho", "E-Commerce (India)", "lever", "meesho", None),
    ("Zeta", "Fintech (India)", "lever", "zeta", None),
    ("Hevo Data", "Data SaaS (India)", "lever", "hevo", None),
    ("Druva", "Cloud Data (India)", "greenhouse", "druva", None),
    ("Rubrik", "Cloud Security (India/Global)", "greenhouse", "rubrik", None),
    ("Zscaler", "Cybersecurity (India/Global)", "greenhouse", "zscaler", None),
    # Workday Enterprise (India + Global)
    ("Salesforce", "Enterprise Cloud", "workday", "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site", None),
    ("Mastercard", "Fintech", "workday", "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers", None),
    # Global AI, Cloud & Product Companies (Verified Live ATS)
    ("Notion", "Productivity & AI", "ashby", "notion", None),
    ("Perplexity", "AI Search", "ashby", "perplexity", None),
    ("Supabase", "Developer Tools", "ashby", "supabase", None),
    ("Replit", "Developer Tools & AI", "ashby", "replit", None),
    ("Cohere", "AI Models", "ashby", "cohere", None),
    ("ElevenLabs", "AI Audio", "ashby", "elevenlabs", None),
    ("Render", "Cloud Platform", "ashby", "render", None),
    ("Ramp", "Fintech", "ashby", "ramp", None),
    ("Linear", "Developer Tools", "ashby", "linear", None),
    ("MongoDB", "Databases & Cloud", "greenhouse", "mongodb", None),
    ("Figma", "Design & SaaS", "greenhouse", "figma", None),
    ("Databricks", "Data & AI", "greenhouse", "databricks", None),
    ("Datadog", "Observability", "greenhouse", "datadog", None),
    ("Cloudflare", "Cloud & Security", "greenhouse", "cloudflare", None),
    ("Coinbase", "Fintech & Crypto", "greenhouse", "coinbase", None),
    ("Stripe", "Fintech", "greenhouse", "stripe", None),
    ("Palantir", "Data & AI", "lever", "palantir", None),
    ("Okta", "Identity & Security", "greenhouse", "okta", None),
    ("Twilio", "Cloud Comms", "greenhouse", "twilio", None),
    ("GitLab", "DevOps", "greenhouse", "gitlab", None),
    ("Reddit", "Consumer Social", "greenhouse", "reddit", None),
    ("Airbnb", "Consumer Tech", "greenhouse", "airbnb", None),
    ("Dropbox", "Cloud Storage", "greenhouse", "dropbox", None),
    ("Lyft", "Mobility", "greenhouse", "lyft", None),
    ("Robinhood", "Fintech", "greenhouse", "robinhood", None),
    ("Pinterest", "Consumer Tech", "greenhouse", "pinterest", None),
    ("Scale AI", "AI Data", "greenhouse", "scaleai", None),
    ("Zoox", "Autonomous Vehicles", "lever", "zoox", None),
    # Career-page & LinkedIn-tracked Indian Tech
    ("Razorpay", "Fintech", None, None, "https://razorpay.com/jobs/"),
    ("Flipkart", "E-Commerce", None, None, "https://www.flipkartcareers.com/"),
    ("Atlassian", "Enterprise SaaS", None, None, "https://www.atlassian.com/company/careers"),
    ("Google", "Big Tech", None, None, "https://www.google.com/about/careers/applications/"),
    ("Microsoft", "Big Tech", None, None, "https://careers.microsoft.com/"),
    ("Amazon", "Big Tech", None, None, "https://www.amazon.jobs/"),
    ("Zepto", "Quick Commerce", None, None, "https://www.zeptonow.com/careers"),
    ("PhonePe", "Fintech", None, None, "https://www.phonepe.com/careers/"),
    ("Swiggy", "Consumer Tech", None, None, "https://careers.swiggy.com/"),
]


def ensure_default_watchlist_seeded(db: Session, only_if_empty: bool = False) -> None:
    """Populate initial product-based & startup companies into watchlist."""
    if only_if_empty and db.query(CompanyWatchlist).count() > 0:
        return
    for name, industry, ats_prov, ats_tok, career_url in DEFAULT_SEED_COMPANIES:
        slug = slugify_company(name)
        co = db.query(Company).filter(Company.slug == slug).first()
        if co is None:
            co = Company(
                name=name,
                slug=slug,
                industry=industry,
                ats_provider=ats_prov,
                ats_board_token=ats_tok,
                career_page_url=career_url,
                is_discovered_outside_watchlist=False,
            )
            db.add(co)
            db.flush()
        else:
            co.is_discovered_outside_watchlist = False
            if ats_prov and not co.ats_provider:
                co.ats_provider = ats_prov
                co.ats_board_token = ats_tok
            if career_url and not co.career_page_url:
                co.career_page_url = career_url

        if not db.query(CompanyWatchlist).filter(CompanyWatchlist.company_id == co.id).first():
            db.add(CompanyWatchlist(company_id=co.id, industry_group=industry, priority=3, is_active=True))
    db.commit()


def _serialize_watchlist(db: Session, entry: CompanyWatchlist) -> WatchlistItemOut:
    co = entry.company
    open_count = (
        db.query(JobOpportunity)
        .filter(
            JobOpportunity.company_id == co.id,
            JobOpportunity.eligibility_decision == EligibilityDecision.ACCEPT.value,
            JobOpportunity.is_active.is_(True),
        )
        .count()
    )
    return WatchlistItemOut(
        id=entry.id,
        company_id=co.id,
        company_name=co.name,
        company_slug=co.slug,
        industry_group=entry.industry_group or co.industry,
        priority=entry.priority,
        is_active=entry.is_active,
        career_page_url=co.career_page_url,
        ats_provider=co.ats_provider,
        ats_board_token=co.ats_board_token,
        notes=entry.notes,
        open_opportunities_count=open_count,
        last_checked_at=entry.last_checked_at,
        created_at=entry.created_at,
    )


@router.get("", response_model=List[WatchlistItemOut])
def list_watchlist(
    search: Optional[str] = Query(default=None),
    industry: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    query = (
        db.query(CompanyWatchlist)
        .join(Company)
        .options(joinedload(CompanyWatchlist.company))
        .order_by(CompanyWatchlist.priority.asc(), Company.name.asc())
    )
    if search:
        query = query.filter(Company.name.ilike(f"%{search.strip()}%"))
    if industry:
        query = query.filter(CompanyWatchlist.industry_group.ilike(f"%{industry.strip()}%"))

    return [_serialize_watchlist(db, entry) for entry in query.all()]


@router.post("/seed", response_model=List[WatchlistItemOut])
def seed_default_watchlist(db: Session = Depends(get_db)):
    """Populate initial product-based & startup companies into watchlist."""
    ensure_default_watchlist_seeded(db, only_if_empty=False)
    return list_watchlist(search=None, industry=None, db=db)


@router.post("", response_model=WatchlistItemOut)
def add_to_watchlist(req: WatchlistCreateRequest, db: Session = Depends(get_db)):
    slug = slugify_company(req.company_name)
    co = db.query(Company).filter(Company.slug == slug).first()
    if co is None:
        co = Company(
            name=req.company_name.strip(),
            slug=slug,
            industry=req.industry_group,
            career_page_url=req.career_page_url,
            ats_provider=req.ats_provider,
            ats_board_token=req.ats_board_token,
            is_discovered_outside_watchlist=False,
        )
        db.add(co)
        db.flush()
    else:
        co.is_discovered_outside_watchlist = False
        if req.industry_group:
            co.industry = req.industry_group
        if req.career_page_url is not None:
            co.career_page_url = req.career_page_url
        if req.ats_provider is not None:
            co.ats_provider = req.ats_provider
        if req.ats_board_token is not None:
            co.ats_board_token = req.ats_board_token

    entry = db.query(CompanyWatchlist).filter(CompanyWatchlist.company_id == co.id).first()
    if entry is None:
        entry = CompanyWatchlist(
            company_id=co.id,
            priority=req.priority,
            industry_group=req.industry_group,
            notes=req.notes,
            is_active=True,
        )
        db.add(entry)
    else:
        entry.priority = req.priority
        entry.industry_group = req.industry_group or entry.industry_group
        entry.notes = req.notes or entry.notes
        entry.is_active = True

    db.commit()
    db.refresh(entry)
    return _serialize_watchlist(db, entry)


@router.patch("/{watchlist_id}", response_model=WatchlistItemOut)
def update_watchlist_item(watchlist_id: int, req: WatchlistUpdateRequest, db: Session = Depends(get_db)):
    entry = db.query(CompanyWatchlist).options(joinedload(CompanyWatchlist.company)).filter(CompanyWatchlist.id == watchlist_id).first()
    if entry is None:
        raise HTTPException(status_code=404, detail="Watchlist entry not found.")

    if req.priority is not None:
        entry.priority = req.priority
    if req.industry_group is not None:
        entry.industry_group = req.industry_group
        entry.company.industry = req.industry_group
    if req.is_active is not None:
        entry.is_active = req.is_active
    if req.notes is not None:
        entry.notes = req.notes
    if req.career_page_url is not None:
        entry.company.career_page_url = req.career_page_url
    if req.ats_provider is not None:
        entry.company.ats_provider = req.ats_provider
    if req.ats_board_token is not None:
        entry.company.ats_board_token = req.ats_board_token

    db.commit()
    db.refresh(entry)
    return _serialize_watchlist(db, entry)


@router.delete("/{watchlist_id}")
def remove_from_watchlist(watchlist_id: int, db: Session = Depends(get_db)):
    entry = db.query(CompanyWatchlist).filter(CompanyWatchlist.id == watchlist_id).first()
    if entry is None:
        raise HTTPException(status_code=404, detail="Watchlist entry not found.")
    db.delete(entry)
    db.commit()
    return {"deleted": True}


@router.post("/{watchlist_id}/probe-ats", response_model=WatchlistItemOut)
async def auto_probe_company_ats(watchlist_id: int, db: Session = Depends(get_db)):
    """Auto-detect Greenhouse/Lever/Ashby ATS board for a company by probing public endpoints."""
    entry = (
        db.query(CompanyWatchlist)
        .options(joinedload(CompanyWatchlist.company))
        .filter(CompanyWatchlist.id == watchlist_id)
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Watchlist entry not found.")

    provider, token = await probe_company_ats_board(entry.company.name)
    if provider and token:
        entry.company.ats_provider = provider
        entry.company.ats_board_token = token
        db.commit()
        db.refresh(entry)
    return _serialize_watchlist(db, entry)


@router.get("/contacts.csv")
def export_company_hr_contacts_csv(db: Session = Depends(get_db)):
    """Export all monitored companies and their verified public HR/recruiting contacts as CSV."""
    rows = build_company_hr_contacts(db)
    csv_text = render_contacts_csv(rows)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="company_hr_contacts.csv"'},
    )


@router.post("/enrich-contacts")
async def trigger_contact_enrichment(
    max_companies: int = Query(default=250, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """Enrich HR/recruiting contacts from public ATS boards (and Apollo if plan permits)."""
    return await enrich_company_contacts(db, max_companies=max_companies)


@router.post("/import-linkedin-connections")
async def upload_linkedin_connections_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Import an official LinkedIn Connections.csv export to match HR contacts safely."""
    raw = (await file.read()).decode("utf-8", errors="replace")
    return import_linkedin_connections_csv(db, raw)
