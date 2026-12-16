"""面试资料档案表（JD / 生成题库 / 候选人简历）

按用户隔离，保存手动与自动归档的面试资料；删除生成历史不影响档案。
沿用 IF NOT EXISTS 写法兼容启动时 create_all 先行。

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-16 18:30:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_archives (
            id VARCHAR(64) PRIMARY KEY,
            user_id INTEGER NOT NULL,
            kind VARCHAR(16) NOT NULL,
            title VARCHAR(200) NOT NULL DEFAULT '',
            company VARCHAR(120) NOT NULL DEFAULT '',
            role VARCHAR(120) NOT NULL DEFAULT '',
            salary VARCHAR(60) NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            content JSONB NOT NULL DEFAULT '{}'::jsonb,
            content_hash VARCHAR(64) NOT NULL DEFAULT '',
            source_job_id VARCHAR(64),
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP,
            CONSTRAINT fk_interview_archives_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_archives_user_id "
        "ON interview_archives (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_archives_kind "
        "ON interview_archives (kind)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_archives_user_kind_created "
        "ON interview_archives (user_id, kind, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_archives_user_hash "
        "ON interview_archives (user_id, content_hash)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_interview_archives_source_job "
        "ON interview_archives (user_id, source_job_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_archives")