"""interview plan job streaming progress

面试计划/JD 后台任务增加 progress_text 字段：本地模型流式生成时
worker 定期把累计输出写入数据库，前端轮询即可先看到模型正在生成的内容。
只存当前尝试的进度，任务完成/失败/重试时清空。

沿用前一条迁移的做法：容器启动会先走 Base.metadata.create_all，
新列可能已经存在，因此 DDL 带 IF NOT EXISTS，迁移可重复执行。

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-16 16:30:00+08:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE interview_plan_jobs ADD COLUMN IF NOT EXISTS progress_text TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE interview_plan_jobs DROP COLUMN IF EXISTS progress_text")