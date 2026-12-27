"""Folder sharing — document_folder_shares table (File Room ACL).

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("(CURRENT_TIMESTAMP)")


def upgrade() -> None:
    op.create_table(
        "document_folder_shares",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("folder_id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("permission", sa.String(length=10), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("folder_id", "user_id",
                            name="uq_folder_share_user"),
    )
    op.create_index("ix_document_folder_shares_folder_id",
                    "document_folder_shares", ["folder_id"])
    op.create_index("ix_document_folder_shares_organization_id",
                    "document_folder_shares", ["organization_id"])
    op.create_index("ix_document_folder_shares_user_id",
                    "document_folder_shares", ["user_id"])


def downgrade() -> None:
    op.drop_table("document_folder_shares")
