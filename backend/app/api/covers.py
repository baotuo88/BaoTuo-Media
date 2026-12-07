import asyncio
import base64
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.auth import Session, require_admin
from app.api.media import ASSET
from app.schemas.common import Result
from app.schemas.covers import CoverDesign, CoverFont, CoverPreview, CoverSave
from app.schemas.media import AssetView
from app.services.covers import fonts, render, save, source
from app.services.drafts import fields

router = APIRouter(prefix='/api/v1/images/covers', tags=['本地封面排版'], dependencies=[Depends(require_admin)])


@router.get('/fonts', response_model=Result[list[CoverFont]])
async def font_catalog():
    return {'data': await asyncio.to_thread(fonts)}


@router.post('/{id}/preview', response_model=Result[CoverPreview])
async def preview(id: UUID, body: CoverDesign, db: Session, request: Request):
    store = request.app.state.images.store
    original = await source(db, store, id)
    pic, layout = await asyncio.to_thread(render, store, original, body)
    return {'data': {'image_base64': base64.b64encode(pic.original).decode('ascii'), 'mime_type': 'image/'+pic.fmt,
                     'sha256': pic.digest, 'source_sha256': original.sha256, 'width': pic.width, 'height': pic.height, 'layout': layout}}


@router.post('/{id}/save', status_code=201, response_model=Result[AssetView])
async def create(id: UUID, body: CoverSave, db: Session, request: Request):
    return {'data': fields(await save(db, request.app.state.images.store, id, body), ASSET)}
