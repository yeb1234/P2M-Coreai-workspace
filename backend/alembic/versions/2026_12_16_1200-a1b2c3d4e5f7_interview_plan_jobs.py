"""interview plan jobs queue

面试计划 / JD 生成从同步 HTTP 改成后台队列任务：任务归属、状态、阶段、
结果和配额退还都落表，前端刷新后按 user_id 查回进度与结果。
同时建一个部分唯一索引，保证同用户同类型最多只有一个 queued/running 任务。

用 IF NOT EXISTS 是因为容器入口会先跑 ensure_runtime_schema()，
新环境里表可能已经由 metadata.create_all 建好；迁移仍需可重复执行。

Revision ID: a1b2c3d4e5f7
Revises: f9a0b1c2d3e4
Create Date: 2026-12-16 12:00:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "f9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_plan_jobs (
            id VARCHAR NOT NULL,
            user_id INTEGER NOT NULL,
            kind VARCHAR(16) NOT NULL DEFAULT 'plan',
            status VARCHAR(16) NOT NULL DEFAULT 'queued',
            stage VARCHAR(24) NOT NULL DEFAULT 'queued',
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            result JSONB,
            error TEXT,
            attempts INTEGER NOT NULL DEFAULT 0,
            quota_used INTEGER,
            quota_limit INTEGER,
            quota_refunded BOOLEAN NOT NULL DEFAULT FALSE,
            rq_job_id VARCHAR(120),
            created_at TIMESTAMP,
            started_at TIMESTAMP,
            finished_at TIMESTAMP,
            updated_at TIMESTAMP,
            PRIMARY KEY (id),
            CONSTRAINT fk_interview_plan_jobs_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_jobs_user_id "
        "ON interview_plan_jobs (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_jobs_user_kind_created "
        "ON interview_plan_jobs (user_id, kind, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_jobs_user_status "
        "ON interview_plan_jobs (user_id, status)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_jobs_status "
        "ON interview_plan_jobs (status)"
    )
    # 同一用户同一类任务最多一个活跃任务（排队/运行中），防并发重复提交
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_interview_plan_jobs_active "
        "ON interview_plan_jobs (user_id, kind) "
        "WHERE status IN ('queued', 'running')"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_plan_jobs")