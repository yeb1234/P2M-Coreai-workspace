"""用户加入题库的新题（模拟面试计划生成题入库）

按用户隔离，静态题库 JSON 仍保持只读；新题通过 interview_library 合并展示。
沿用 IF NOT EXISTS 写法兼容启动时 create_all 先行。

Revision ID: a7c8d9e0f1a2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-17 03:30:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "a7c8d9e0f1a2"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_questions (
            id VARCHAR(64) PRIMARY KEY,
            user_id INTEGER NOT NULL,
            zone VARCHAR(16) NOT NULL DEFAULT 'new',
            status VARCHAR(16) NOT NULL DEFAULT 'published',
            track VARCHAR(16) NOT NULL DEFAULT 'general',
            type VARCHAR(24) NOT NULL DEFAULT 'concept',
            difficulty VARCHAR(16) NOT NULL DEFAULT '中档',
            source VARCHAR(32) NOT NULL DEFAULT 'AI生成',
            title VARCHAR(200) NOT NULL DEFAULT '',
            question TEXT NOT NULL,
            answer TEXT NOT NULL DEFAULT '',
            group_key VARCHAR(40) NOT NULL DEFAULT 'custom',
            group_label VARCHAR(80) NOT NULL DEFAULT '新题收藏',
            resume_group VARCHAR(60) NOT NULL DEFAULT 'custom',
            resume_group_label VARCHAR(120) NOT NULL DEFAULT 'AI 新增',
            chapter VARCHAR(120) NOT NULL DEFAULT '',
            tags JSONB NOT NULL DEFAULT '[]'::jsonb,
            rubric JSONB NOT NULL DEFAULT '[]'::jsonb,
            follow_ups JSONB NOT NULL DEFAULT '[]'::jsonb,
            extra JSONB NOT NULL DEFAULT '{}'::jsonb,
            content_hash VARCHAR(64) NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL DEFAULT now(),
            updated_at TIMESTAMP,
            CONSTRAINT fk_interview_questions_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_questions_user_id "
        "ON interview_questions (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_questions_user_created "
        "ON interview_questions (user_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_questions_user_track "
        "ON interview_questions (user_id, track)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_interview_questions_user_hash "
        "ON interview_questions (user_id, content_hash)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_questions")