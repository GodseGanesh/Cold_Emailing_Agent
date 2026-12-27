from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import ContactStatus
from app.db.session import get_db
from app.models import Contact, EmailDraft
from app.schemas.contact import ContactCreate, ContactOut, DraftOut

router = APIRouter(prefix="/contacts", tags=["contacts"])


@router.post("", response_model=ContactOut, status_code=201)
def create_contact(payload: ContactCreate, db: Session = Depends(get_db)):
    data = payload.model_dump()
    data["email"] = data["email"].strip().lower()
    contact = Contact(**data)
    db.add(contact)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Contact with this email already exists")
    return contact


@router.get("", response_model=list[ContactOut])
def list_contacts(status: ContactStatus | None = None, limit: int = 100, db: Session = Depends(get_db)):
    q = select(Contact).order_by(Contact.id).limit(min(limit, 500))
    if status:
        q = q.where(Contact.status == status.value)
    return db.scalars(q).all()


@router.get("/{contact_id}", response_model=ContactOut)
def get_contact(contact_id: int, db: Session = Depends(get_db)):
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    return contact


@router.get("/{contact_id}/drafts", response_model=list[DraftOut])
def contact_drafts(contact_id: int, db: Session = Depends(get_db)):
    return db.scalars(
        select(EmailDraft).where(EmailDraft.contact_id == contact_id).order_by(EmailDraft.id.desc())
    ).all()


@router.post("/{contact_id}/reset", response_model=ContactOut)
def reset_contact(contact_id: int, db: Session = Depends(get_db)):
    """Put a contact back to `pending` (e.g. to re-run a dry run)."""
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(404, "Contact not found")
    contact.status = ContactStatus.PENDING.value
    contact.error = None
    db.commit()
    return contact
