"""面试安排与复盘表

新增 interview_schedules（面试安排）与 interview_reviews（一对一复盘），
安排通过 calendar_item_id 与 schedule_items 中的日历事件联动。

沿用前一条迁移的做法：容器启动会先走 Base.metadata.create_all，
表可能已经存在，因此 DDL 全部带 IF NOT EXISTS，迁移可重复执行。

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f7
Create Date: 2026-12-16 15:00:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_schedules (
            id VARCHAR NOT NULL,
            user_id INTEGER NOT NULL,
            company VARCHAR(120) NOT NULL,
            role VARCHAR(120) NOT NULL,
            salary VARCHAR(60) NOT NULL DEFAULT '',
            jd_text TEXT NOT NULL DEFAULT '',
            jd_job_id VARCHAR(80),
            round_type VARCHAR(16) NOT NULL DEFAULT 'first',
            round_note VARCHAR(80) NOT NULL DEFAULT '',
            has_senior_leader BOOLEAN NOT NULL DEFAULT FALSE,
            has_boss BOOLEAN NOT NULL DEFAULT FALSE,
            interviewer_names VARCHAR(240) NOT NULL DEFAULT '',
            meeting_mode VARCHAR(16) NOT NULL DEFAULT 'video',
            location VARCHAR(300) NOT NULL DEFAULT '',
            scheduled_at TIMESTAMP NOT NULL,
            duration_minutes INTEGER NOT NULL DEFAULT 60,
            status VARCHAR(16) NOT NULL DEFAULT 'scheduled',
            calendar_item_id VARCHAR(64),
            notes TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT fk_interview_schedules_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_schedules_user_scheduled "
        "ON interview_schedules (user_id, scheduled_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_schedules_user_status "
        "ON interview_schedules (user_id, status)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_schedules_user_created "
        "ON interview_schedules (user_id, created_at)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS interview_reviews (
            id VARCHAR NOT NULL,
            user_id INTEGER NOT NULL,
            schedule_id VARCHAR NOT NULL,
            result VARCHAR(16) NOT NULL DEFAULT 'pending',
            overall_rating SMALLINT,
            difficulty_rating SMALLINT,
            questions_asked TEXT NOT NULL DEFAULT '',
            went_well TEXT NOT NULL DEFAULT '',
            went_poorly TEXT NOT NULL DEFAULT '',
            interviewer_feedback TEXT NOT NULL DEFAULT '',
            next_actions TEXT NOT NULL DEFAULT '',
            follow_up_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_interview_reviews_schedule_id UNIQUE (schedule_id),
            CONSTRAINT fk_interview_reviews_user
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            CONSTRAINT fk_interview_reviews_schedule
                FOREIGN KEY (schedule_id) REFERENCES interview_schedules(id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_interview_reviews_user_id "
        "ON interview_reviews (user_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS interview_reviews")
    op.execute("DROP TABLE IF EXISTS interview_schedules")