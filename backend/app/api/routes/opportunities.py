"""Dashboard summary and opportunity feed API routes."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models.entities import JobOpportunity, LinkedInPost, SourceMonitoringStatus
from app.models.enums import EligibilityDecision, OpportunityCategory
from app.schemas import DashboardSummaryOut, OpportunityOut
from app.services.notifications.dispatcher import dispatch_instant_notifications
from app.services.verifier import verify_and_update_opportunity

router = APIRouter(prefix="/api/v1", tags=["opportunities"])


@router.get("/dashboard/summary", response_model=DashboardSummaryOut)
def get_dashboard_summary(db: Session = Depends(get_db)) -> DashboardSummaryOut:
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    soon = now + timedelta(days=7)

    accept_q = db.query(JobOpportunity).filter(JobOpportunity.eligibility_decision == EligibilityDecision.ACCEPT.value)
    total_eligible = accept_q.count()
    new_today = accept_q.filter(JobOpportunity.first_detected_at >= today_start).count()
    internships = accept_q.filter(JobOpportunity.category == OpportunityCategory.INTERNSHIP.value).count()
    fresher_ft = accept_q.filter(JobOpportunity.category == OpportunityCategory.FRESHER_FULLTIME.value).count()
    needs_review = (
        db.query(JobOpportunity)
        .filter(JobOpportunity.eligibility_decision == EligibilityDecision.NEEDS_REVIEW.value)
        .count()
    )
    linkedin_count = (
        db.query(LinkedInPost)
        .join(JobOpportunity, LinkedInPost.opportunity_id == JobOpportunity.id)
        .filter(JobOpportunity.eligibility_decision != EligibilityDecision.REJECT.value)
        .count()
    )
    companies_hiring = accept_q.with_entities(JobOpportunity.company_name).distinct().count()
    approaching_deadlines = accept_q.filter(
        JobOpportunity.application_deadline.is_not(None),
        JobOpportunity.application_deadline >= now,
        JobOpportunity.application_deadline <= soon,
    ).count()

    sources = db.query(SourceMonitoringStatus).all()
    active_sources = sum(1 for s in sources if s.is_enabled)
    failing_sources = sum(1 for s in sources if s.consecutive_failures > 0)

    return DashboardSummaryOut(
        total_eligible_opportunities=total_eligible,
        new_opportunities_today=new_today,
        internship_opportunities=internships,
        fresher_fulltime_opportunities=fresher_ft,
        needs_review_count=needs_review,
        linkedin_announcements_count=linkedin_count,
        companies_currently_hiring=companies_hiring,
        approaching_deadlines_count=approaching_deadlines,
        monitoring_active_sources=active_sources,
        monitoring_failing_sources=failing_sources,
    )


@router.get("/opportunities", response_model=List[OpportunityOut])
def list_opportunities(
    decision: Optional[str] = Query(default=EligibilityDecision.ACCEPT.value),
    category: Optional[str] = Query(default=None),
    company: Optional[str] = Query(default=None),
    title: Optional[str] = Query(default=None),
    location: Optional[str] = Query(default=None),
    graduation_year: Optional[str] = Query(default=None),
    technology: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
    work_mode: Optional[str] = Query(default=None),
    detected_after: Optional[datetime] = Query(default=None),
    saved_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """List opportunities with rich multi-criteria filtering. Discards REJECT by default."""
    query = db.query(JobOpportunity).options(joinedload(JobOpportunity.sources))

    if decision:
        query = query.filter(JobOpportunity.eligibility_decision == decision)
    else:
        query = query.filter(JobOpportunity.eligibility_decision != EligibilityDecision.REJECT.value)

    if category:
        query = query.filter(JobOpportunity.category == category)
    if company:
        query = query.filter(JobOpportunity.company_name.ilike(f"%{company.strip()}%"))
    if title:
        query = query.filter(JobOpportunity.title.ilike(f"%{title.strip()}%"))
    if location:
        query = query.filter(
            or_(
                JobOpportunity.location.ilike(f"%{location.strip()}%"),
                JobOpportunity.work_mode.ilike(f"%{location.strip()}%"),
            )
        )
    if source:
        query = query.filter(JobOpportunity.primary_source == source)
    if work_mode:
        query = query.filter(JobOpportunity.work_mode == work_mode)
    if detected_after:
        query = query.filter(JobOpportunity.first_detected_at >= detected_after)
    if saved_only:
        query = query.filter(JobOpportunity.is_saved.is_(True))

    rows = (
        query.order_by(JobOpportunity.relevance_score.desc(), JobOpportunity.first_detected_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    # JSON array filters (portable across SQLite & PostgreSQL)
    if graduation_year:
        yr = graduation_year.strip()
        rows = [r for r in rows if yr in (r.graduation_batches or [])]
    if technology:
        tech_low = technology.strip().lower()
        rows = [
            r
            for r in rows
            if any(tech_low in s.lower() for s in (r.required_skills or []))
            or tech_low in (r.title or "").lower()
            or tech_low in (r.description or "").lower()
        ]

    return rows


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityOut)
def get_opportunity(opportunity_id: int, db: Session = Depends(get_db)):
    opp = (
        db.query(JobOpportunity)
        .options(joinedload(JobOpportunity.sources))
        .filter(JobOpportunity.id == opportunity_id)
        .first()
    )
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    return opp


@router.patch("/opportunities/{opportunity_id}/decision", response_model=OpportunityOut)
async def update_opportunity_decision(
    opportunity_id: int,
    decision: EligibilityDecision = Query(...),
    notify_if_accepted: bool = Query(default=True),
    db: Session = Depends(get_db),
):
    opp = db.query(JobOpportunity).filter(JobOpportunity.id == opportunity_id).first()
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    opp.eligibility_decision = decision.value
    opp.eligibility_reason = f"Manually reviewed -> {decision.value}"
    db.commit()
    db.refresh(opp)
    if notify_if_accepted and decision == EligibilityDecision.ACCEPT:
        await dispatch_instant_notifications(db, opp)
        db.refresh(opp)
    return opp


@router.post("/opportunities/{opportunity_id}/save", response_model=OpportunityOut)
def toggle_save_opportunity(opportunity_id: int, db: Session = Depends(get_db)):
    opp = db.query(JobOpportunity).filter(JobOpportunity.id == opportunity_id).first()
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    opp.is_saved = not opp.is_saved
    db.commit()
    db.refresh(opp)
    return opp


@router.post("/opportunities/{opportunity_id}/verify", response_model=OpportunityOut)
async def verify_opportunity_link(opportunity_id: int, db: Session = Depends(get_db)):
    opp = db.query(JobOpportunity).filter(JobOpportunity.id == opportunity_id).first()
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    return await verify_and_update_opportunity(db, opp)
