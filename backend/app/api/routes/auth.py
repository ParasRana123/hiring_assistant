"""Gmail OAuth 2.0 endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.integrations.gmail.oauth import (
    GmailCredentialsMissingError,
    create_gmail_authorization_url,
    disconnect_gmail,
    exchange_gmail_code,
    get_or_create_default_user,
)
from app.integrations.gmail.reader import get_gmail_client
from app.models.entities import OAuthToken

router = APIRouter(prefix="/api/v1/auth/gmail", tags=["auth"])


@router.get("/status")
def gmail_auth_status(db: Session = Depends(get_db)):
    user = get_or_create_default_user(db)
    token_row = (
        db.query(OAuthToken)
        .filter(OAuthToken.user_id == user.id, OAuthToken.provider == "gmail")
        .first()
    )
    return {
        "connected": token_row is not None,
        "account_email": token_row.account_email if token_row else None,
        "scopes": token_row.scopes if token_row else [],
        "expires_at": token_row.expires_at if token_row else None,
    }


@router.get("/url")
def get_gmail_auth_url():
    try:
        auth_url, state = create_gmail_authorization_url()
        return {"auth_url": auth_url, "state": state}
    except GmailCredentialsMissingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/callback")
def gmail_oauth_callback(
    code: str = Query(...),
    state: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    try:
        token_row = exchange_gmail_code(db, code=code, state=state)
        client = get_gmail_client(db)
        if client:
            try:
                email_addr = client.get_profile_email()
                if email_addr:
                    token_row.account_email = email_addr
                    db.commit()
            except Exception:
                pass
        return {
            "status": "connected",
            "account_email": token_row.account_email,
            "message": "Gmail OAuth 2.0 connected and encrypted at rest.",
        }
    except GmailCredentialsMissingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/disconnect")
def disconnect_gmail_account(db: Session = Depends(get_db)):
    removed = disconnect_gmail(db)
    return {"disconnected": removed}
