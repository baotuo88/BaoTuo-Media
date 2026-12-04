from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.api.auth import Session, require_admin
from app.models import AIModel, AIProvider
from app.schemas.ai import Kind, ModelInput, ModelView, Probe, ProviderInput, ProviderView
from app.schemas.common import ErrorResponse, Result
from app.services.provider_keys import AIError, seal

router = APIRouter(prefix='/api/v1', tags=['AI 模型管理'], dependencies=[Depends(require_admin)],
                   responses={s: {'model': ErrorResponse} for s in (401, 403, 404, 409, 422, 502, 503, 504)})


async def row(db, cls, key):
    obj = await db.get(cls, key, with_for_update=True)
    if obj is None:
        raise AIError('not_found', '记录不存在。', 404)
    return obj


def view(p):
    return ProviderView(id=p.id, name=p.name, base_url=p.base_url, protocol=p.protocol,
                        timeout=p.config_json.get('timeout', 30), retries=p.config_json.get('retries', 1),
                        is_enabled=p.is_enabled, key_mask='••••••••' if p.api_key_ciphertext else None)


@router.get('/providers')
async def providers(db: Session) -> Result[list[ProviderView]]:
    return Result(data=[view(p) for p in await db.scalars(select(AIProvider).order_by(AIProvider.name, AIProvider.id))])


async def save_provider(db, p, body):
    if p.base_url != body.base_url or p.protocol != body.protocol:
        p.api_key_ciphertext = None
    if body.api_key:
        p.api_key_ciphertext = seal(p.id, body.api_key.get_secret_value())
    p.name, p.protocol, p.base_url = body.name, body.protocol, body.base_url
    p.config_json = {**(p.config_json or {}), 'timeout': body.timeout, 'retries': body.retries}
    p.is_enabled, p.updated_at = body.is_enabled, func.now()
    if not p.is_enabled:
        await db.execute(update(AIModel).where(AIModel.provider_id == p.id, AIModel.is_default).values(is_default=False, updated_at=func.now()))
    await db.commit()
    return Result(data=view(p))


@router.post('/providers', status_code=201)
async def add_provider(body: ProviderInput, db: Session) -> Result[ProviderView]:
    p = AIProvider(id=uuid4(), provider_type='llm')  # legacy category; model_type drives actual routing
    db.add(p)
    return await save_provider(db, p, body)


@router.put('/providers/{provider_id}')
async def edit_provider(provider_id: UUID, body: ProviderInput, db: Session) -> Result[ProviderView]:
    return await save_provider(db, await row(db, AIProvider, provider_id), body)


@router.delete('/providers/{provider_id}/key', status_code=204)
async def clear_key(provider_id: UUID, db: Session) -> Response:
    p = await row(db, AIProvider, provider_id)
    p.api_key_ciphertext, p.updated_at = None, func.now()
    await db.commit()
    return Response(status_code=204)


@router.delete('/providers/{provider_id}', status_code=204)
async def remove_provider(provider_id: UUID, db: Session) -> Response:
    await db.delete(await row(db, AIProvider, provider_id))
    await db.commit()
    return Response(status_code=204)


@router.post('/providers/{provider_id}/test')
async def probe(provider_id: UUID, request: Request) -> Result[Probe]:
    return Result(data=await request.app.state.ai.probe(provider_id))


@router.get('/models')
async def list_models(db: Session, model_type: Kind | None = None, provider_id: UUID | None = None) -> Result[list[ModelView]]:
    query = select(AIModel).order_by(AIModel.name, AIModel.id)
    if model_type:
        query = query.where(AIModel.model_type == model_type)
    if provider_id:
        query = query.where(AIModel.provider_id == provider_id)
    return Result(data=[ModelView.model_validate(m) for m in await db.scalars(query)])


async def save_model(db, p, obj, body):
    if body.is_default:
        if not p.is_enabled:
            raise AIError('provider_disabled', '停用供应商的模型不能设为默认。', 409)
        await db.execute(update(AIModel).where(AIModel.model_type == body.model_type, AIModel.is_default)
                         .values(is_default=False, updated_at=func.now()))
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(obj, key, value)
    obj.updated_at = func.now()
    db.add(obj)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AIError('model_conflict', '模型名称重复或默认模型已被并发修改。', 409) from None
    await db.refresh(obj)
    return Result(data=ModelView.model_validate(obj))


@router.post('/providers/{provider_id}/models', status_code=201)
async def add_model(provider_id: UUID, body: ModelInput, db: Session) -> Result[ModelView]:
    p = await row(db, AIProvider, provider_id)
    return await save_model(db, p, AIModel(provider_id=p.id), body)


@router.put('/models/{model_id}')
async def edit_model(model_id: UUID, body: ModelInput, db: Session) -> Result[ModelView]:
    obj = await row(db, AIModel, model_id)
    return await save_model(db, await row(db, AIProvider, obj.provider_id), obj, body)


@router.delete('/models/{model_id}', status_code=204)
async def remove_model(model_id: UUID, db: Session) -> Response:
    await db.delete(await row(db, AIModel, model_id))
    await db.commit()
    return Response(status_code=204)
