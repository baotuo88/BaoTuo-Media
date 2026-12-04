"""Single local administrator and server-side authentication state."""
from alembic import op

revision = '0002_admin_auth'
down_revision = '0001_initial'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Multiple legacy users cause an atomic failure. Never choose or delete one automatically.
    op.execute('CREATE UNIQUE INDEX uq_app_users_single_admin ON app_users ((true))')
    op.execute('''CREATE TABLE admin_sessions (
        digest VARCHAR(64) PRIMARY KEY,
        user_id UUID NOT NULL UNIQUE REFERENCES app_users(id) ON DELETE CASCADE,
        expires_at TIMESTAMPTZ NOT NULL)''')
    op.execute('CREATE INDEX ix_admin_sessions_expires_at ON admin_sessions(expires_at)')
    op.execute('''CREATE TABLE admin_login_window (
        slot SMALLINT PRIMARY KEY CHECK (slot = 1), failures INTEGER NOT NULL,
        resets_at TIMESTAMPTZ NOT NULL)''')
    op.execute('INSERT INTO admin_login_window VALUES (1, 0, now())')


def downgrade() -> None:
    op.drop_table('admin_sessions')
    op.drop_table('admin_login_window')
    op.drop_index('uq_app_users_single_admin', table_name='app_users')
