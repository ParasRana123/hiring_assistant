"""Monitoring status and manual poll trigger endpoints."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.entities import MonitoringJob, SourceMonitoringStatus
from app.schemas import SourceStatusOut
from app.workers.tasks import (
    run_ats_monitoring_cycle,
    run_career_pages_cycle,
    run_global_discovery_cycle,
    run_gmail_monitoring_cycle,
    run_verification_cycle,
)

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


@router.get("/status", response_model=List[SourceStatusOut])
def get_monitoring_status(db: Session = Depends(get_db)):
    return db.query(SourceMonitoringStatus).order_by(SourceMonitoringStatus.source_name.asc()).all()


@router.get("/jobs")
def get_recent_monitoring_jobs(db: Session = Depends(get_db)):
    jobs = db.query(MonitoringJob).order_by(MonitoringJob.started_at.desc()).limit(25).all()
    return [
        {
            "id": j.id,
            "source_name": j.source_name,
            "status": j.status,
            "items_scanned": j.items_scanned,
            "items_new": j.items_new,
            "latency_ms": j.latency_ms,
            "error_message": j.error_message,
            "started_at": j.started_at,
            "finished_at": j.finished_at,
        }
        for j in jobs
    ]


@router.post("/run/{source}")
async def run_monitoring_now(source: str, db: Session = Depends(get_db)):
    src = source.lower().strip()
    if src == "ats":
        return await run_ats_monitoring_cycle(db)
    if src == "careers":
        return await run_career_pages_cycle(db)
    if src == "gmail":
        return await run_gmail_monitoring_cycle(db)
    if src == "verify":
        checked = await run_verification_cycle(db)
        return {"verified_count": checked}
    if src == "global":
        return await run_global_discovery_cycle(db)
    raise HTTPException(
        status_code=400,
        detail=f"Unknown monitoring source '{source}'. Use ats|careers|gmail|verify|global.",
    )
