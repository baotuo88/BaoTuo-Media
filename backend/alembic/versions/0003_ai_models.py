"""Normalized model catalog. Preserve provider records and opaque legacy keys."""
from alembic import op

revision = '0003_ai_models'
down_revision = '0002_admin_auth'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('''CREATE TABLE ai_models (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        provider_id UUID NOT NULL REFERENCES ai_providers(id) ON DELETE CASCADE,
        name VARCHAR(160) NOT NULL, model_type VARCHAR(10) NOT NULL CHECK(model_type IN ('text','image')),
        is_enabled BOOLEAN NOT NULL DEFAULT true, is_default BOOLEAN NOT NULL DEFAULT false,
        capabilities JSONB NOT NULL DEFAULT '{}'::jsonb, parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE(provider_id, model_type, name), CHECK(NOT is_default OR is_enabled))''')
    op.execute('CREATE UNIQUE INDEX uq_ai_models_default_type ON ai_models(model_type) WHERE is_default')
    # Ambiguous legacy defaults require an administrator's decision, not an arbitrary winner.
    op.execute('''INSERT INTO ai_models(provider_id,name,model_type,is_enabled,is_default)
        SELECT id,default_model,CASE WHEN provider_type='llm' THEN 'text' ELSE 'image' END,is_enabled,
        is_enabled AND is_default AND count(*) FILTER (WHERE is_enabled AND is_default)
        OVER (PARTITION BY provider_type)=1 FROM ai_providers WHERE length(trim(default_model))>0''')


def downgrade() -> None:
    op.drop_table('ai_models')
