"""M04 内容审核：reviews / publications / metrics；drafts 增加 approved_revision

Revision ID: 0004_m04_review
Revises: 0003_m03_runs
Create Date: 2026-12-31
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_m04_review"
down_revision: str | None = "0003_m03_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("drafts", sa.Column("approved_revision", sa.Integer(), nullable=True))

    op.create_table(
        "reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("draft_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("draft_id", "revision", name="uq_reviews_draft_revision"),
        sa.CheckConstraint("decision IN ('approve','reject')", name="ck_reviews_decision"),
    )
    op.create_index("ix_reviews_workspace", "reviews", ["workspace_id"])

    op.create_table(
        "publications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("draft_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("product_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(length=60), nullable=False),
        sa.Column("account_alias", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="prepared"),
        sa.Column("package_key", sa.String(length=255), nullable=False),
        sa.Column("package_sha256", sa.String(length=64), nullable=False),
        sa.Column("manifest", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("artifact_url", sa.String(length=500), nullable=True),
        sa.Column("receipt", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "channel", "account_alias", "draft_id", "draft_revision", name="uq_publications_scope"),
        sa.CheckConstraint(
            "status IN ('prepared','submitted','confirmed','unknown','pending_verification')",
            name="ck_publications_status",
        ),
    )
    op.create_index("ix_publications_workspace", "publications", ["workspace_id"])

    op.create_table(
        "metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("work_id", sa.String(length=120), nullable=False),
        sa.Column("window_key", sa.String(length=8), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="channel"),
        sa.Column("visitors", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("orders", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("test_orders_excluded", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("captured_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "work_id", "window_key", "source", name="uq_metrics_scope"),
        sa.CheckConstraint("window_key IN ('24h','72h','7d')", name="ck_metrics_window"),
        sa.CheckConstraint("source IN ('channel','manual','test')", name="ck_metrics_source"),
    )


def downgrade() -> None:
    op.drop_table("metrics")
    op.drop_index("ix_publications_workspace", table_name="publications")
    op.drop_table("publications")
    op.drop_index("ix_reviews_workspace", table_name="reviews")
    op.drop_table("reviews")
    op.drop_column("drafts", "approved_revision")
