"""面试计划/JD 任务事件日志表

记录任务提交、入队、开始、阶段切换、重试、失败、完成、自动恢复等事件，
支撑前端展示生成日志与排障。沿用 IF NOT EXISTS 写法兼容 create_all 先行。

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-16 17:10:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_plan_job_logs (
            id SERIAL PRIMARY KEY,
            job_id VARCHAR(64) NOT NULL,
            user_id INTEGER NOT NULL,
            level VARCHAR(16) NOT NULL DEFAULT 'info',
            event VARCHAR(32) NOT NULL,
            message TEXT NOT NULL DEFAULT '',
            detail JSONB,
            created_at TIMESTAMP NOT NULL,
            CONSTRAINT fk_interview_plan_job_logs_job
                FOREIGN KEY (job_id) REFERENCES interview_plan_jobs(id) ON DELETE CASCADE,
            CONSTRAINT fk_interview_plan_job_logs_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_job_logs_job_created "
        "ON interview_plan_job_logs (job_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_plan_job_logs_user_created "
        "ON interview_plan_job_logs (user_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_plan_job_logs")