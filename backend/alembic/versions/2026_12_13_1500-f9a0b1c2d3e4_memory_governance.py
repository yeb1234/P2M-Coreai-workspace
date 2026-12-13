"""memory governance fields

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
Create Date: 2026-12-13 15:00:00+08:00

自动记忆从「直接生效」改成「先待确认」。旧数据默认 confirmed，
升级后不会突然从提示词里消失；新增列和索引都用 IF NOT EXISTS，
完整版启动时 upgrade_postgres 也会做同样的补齐。
"""

from typing import Sequence, Union

from alembic import op

revision: str = "f9a0b1c2d3e4"
down_revision: Union[str, None] = "e8f9a0b1c2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE memory_items ADD COLUMN IF NOT EXISTS "
        "status VARCHAR(16) NOT NULL DEFAULT 'confirmed'"
    )
    op.execute(
        "ALTER TABLE memory_items ADD COLUMN IF NOT EXISTS "
        "source_session_id VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE memory_items ADD COLUMN IF NOT EXISTS "
        "source_message_id VARCHAR(64)"
    )
    op.execute(
        "ALTER TABLE memory_items ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMP"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_memory_items_user_status "
        "ON memory_items (user_id, status)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memory_items_user_status")
    op.execute("ALTER TABLE memory_items DROP COLUMN IF EXISTS reviewed_at")
    op.execute("ALTER TABLE memory_items DROP COLUMN IF EXISTS source_message_id")
    op.execute("ALTER TABLE memory_items DROP COLUMN IF EXISTS source_session_id")
    op.execute("ALTER TABLE memory_items DROP COLUMN IF EXISTS status")
