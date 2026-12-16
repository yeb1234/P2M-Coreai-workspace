"""出题缓存/版本字段、统一事件日志表与重复索引清理

- interview_plan_jobs 增加 input_hash / prompt_version / result_version /
  cache_hit / reused_from_job_id，用于出题缓存命中与版本审计；
- 新建 system_event_logs，统一记录归档、面试安排、缓存清理等跨领域事件；
- 删除历史遗留的重复索引（主键重复索引、被复合/唯一索引覆盖的前缀索引）。

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-16 22:10:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PLAN_JOB_COLUMNS = (
    "ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS input_hash VARCHAR(64)",
    "ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS prompt_version VARCHAR(48)",
    "ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS result_version VARCHAR(24)",
    "ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS cache_hit BOOLEAN NOT NULL DEFAULT false",
    "ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS reused_from_job_id VARCHAR(64)",
)

# 历史 create_all / 旧模型留下的重复索引：要么和主键索引重复，要么被复合/唯一索引前缀覆盖。
_REDUNDANT_INDEXES = (
    "ix_categories_id",
    "ix_watch_history_id",
    "ix_ai_jobs_id",
    "ix_app_settings_key",
    "ix_notes_id",
    "ix_chat_sessions_id",
    "ix_chat_messages_id",
    "ix_users_id",
    "ix_user_data_id",
    "ix_schedule_items_id",
    "ix_calendar_events_id",
    "ix_asset_repositories_slug",
    "ix_interview_archives_user_id",
    "ix_interview_plan_jobs_user_id",
    "ix_interview_attempts_user_id",
    "ix_interview_attempts_created_at",
    "ix_interview_card_states_user_id",
    "ix_interview_question_reports_user_id",
    "ix_interview_question_reports_question_id",
)


def upgrade() -> None:
    for statement in _PLAN_JOB_COLUMNS:
        op.execute(statement)

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS system_event_logs (
            id SERIAL PRIMARY KEY,
            category VARCHAR(32) NOT NULL,
            level VARCHAR(16) NOT NULL DEFAULT 'info',
            event VARCHAR(64) NOT NULL,
            message TEXT NOT NULL DEFAULT '',
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            entity_type VARCHAR(32) NOT NULL DEFAULT '',
            entity_id VARCHAR(80) NOT NULL DEFAULT '',
            detail JSONB,
            request_id VARCHAR(64) NOT NULL DEFAULT '',
            schema_version VARCHAR(16) NOT NULL DEFAULT 'v1',
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_system_event_logs_category_created "
        "ON system_event_logs (category, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_system_event_logs_entity "
        "ON system_event_logs (entity_type, entity_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_system_event_logs_user_created "
        "ON system_event_logs (user_id, created_at)"
    )

    for index_name in _REDUNDANT_INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {index_name}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS system_event_logs")
    for column in ("reused_from_job_id", "cache_hit", "result_version", "prompt_version", "input_hash"):
        op.execute(f"ALTER TABLE interview_plan_jobs DROP COLUMN IF EXISTS {column}")
    # 被删除的重复索引不恢复：它们不承载唯一约束，只是历史冗余。