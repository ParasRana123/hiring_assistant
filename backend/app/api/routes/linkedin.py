"""LinkedIn Hiring Intelligence API routes."""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models.entities import LinkedInPost
from app.schemas import LinkedInImportItem, LinkedInManualIngestRequest, LinkedInPostOut, OpportunityOut
from app.services.linkedin.ingestion import (
    ingest_linkedin_import_batch,
    ingest_manual_linkedin_post,
    sync_gmail_linkedin_notifications,
)
from app.services.monitors.global_discovery import register_discovered_company_ats

router = APIRouter(prefix="/api/v1/linkedin", tags=["linkedin"])


@router.get("/posts", response_model=List[LinkedInPostOut])
def list_linkedin_posts(
    decision: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    query = (
        db.query(LinkedInPost)
        .options(joinedload(LinkedInPost.opportunity), joinedload(LinkedInPost.recruiter))
        .order_by(LinkedInPost.detected_at.desc())
    )
    posts = query.limit(limit).all()
    results: List[LinkedInPostOut] = []
    for p in posts:
        opp = p.opportunity
        if decision and (opp is None or opp.eligibility_decision != decision):
            continue
        results.append(
            LinkedInPostOut(
                id=p.id,
                opportunity_id=p.opportunity_id,
                post_url=p.post_url,
                application_url=p.application_url,
                post_content=p.post_content,
                ingestion_channel=p.ingestion_channel,
                detected_at=p.detected_at,
                recruiter_name=p.recruiter.name if p.recruiter else None,
                recruiter_designation=p.recruiter.designation if p.recruiter else None,
                company_name=opp.company_name if opp else None,
                job_title=opp.title if opp else None,
                category=opp.category if opp else None,
                eligibility_decision=opp.eligibility_decision if opp else None,
                eligibility_reason=opp.eligibility_reason if opp else None,
                relevance_score=opp.relevance_score if opp else None,
            )
        )
    return results


@router.post("/ingest/url", response_model=OpportunityOut)
async def ingest_linkedin_url(req: LinkedInManualIngestRequest, db: Session = Depends(get_db)):
    opp, _ = await ingest_manual_linkedin_post(db, req)
    if opp and (req.application_url or req.post_url or opp.application_url):
        register_discovered_company_ats(
            db,
            opp.company_name,
            opp.application_url or req.application_url or req.post_url,
        )
    return opp


@router.post("/ingest/import", response_model=List[OpportunityOut])
async def import_linkedin_posts(items: List[LinkedInImportItem], db: Session = Depends(get_db)):
    return await ingest_linkedin_import_batch(db, items)


@router.post("/sync-gmail")
async def trigger_gmail_sync(max_results: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db)):
    try:
        return await sync_gmail_linkedin_notifications(db, max_results=max_results)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
