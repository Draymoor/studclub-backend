from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_session

router = APIRouter()


@router.get('/api/health')
def health(db: Session = Depends(get_session)):
    return {'status': 'ok'}
