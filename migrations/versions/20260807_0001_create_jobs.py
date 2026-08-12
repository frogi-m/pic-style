"""create photo style jobs

Revision ID: 20260807_0001
Revises:
Create Date: 2026-08-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260807_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "photo_style_jobs",
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("request_json", sa.Text(), nullable=False),
        sa.Column("request_summary_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("provider_name", sa.String(length=128), nullable=False),
        sa.Column("provider_version", sa.String(length=64), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_json", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("job_id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_job_tenant_idempotency"),
    )
    op.create_index("ix_photo_style_jobs_tenant_id", "photo_style_jobs", ["tenant_id"])
    op.create_index("ix_photo_style_jobs_status", "photo_style_jobs", ["status"])
    op.create_index("ix_photo_style_jobs_expires_at", "photo_style_jobs", ["expires_at"])
    op.create_index("ix_job_status_heartbeat", "photo_style_jobs", ["status", "heartbeat_at"])


def downgrade() -> None:
    op.drop_index("ix_job_status_heartbeat", table_name="photo_style_jobs")
    op.drop_index("ix_photo_style_jobs_expires_at", table_name="photo_style_jobs")
    op.drop_index("ix_photo_style_jobs_status", table_name="photo_style_jobs")
    op.drop_index("ix_photo_style_jobs_tenant_id", table_name="photo_style_jobs")
    op.drop_table("photo_style_jobs")
