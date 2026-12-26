"""File Room — document folders + sheet previews.

Revision ID: f1a2b3c4d5e6
Revises: c9e4f1a72b05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "c9e4f1a72b05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("(CURRENT_TIMESTAMP)")


def upgrade() -> None:
    op.create_table(
        "document_folders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_folders_organization_id",
                    "document_folders", ["organization_id"])
    op.create_index("ix_document_folders_parent_id",
                    "document_folders", ["parent_id"])

    op.add_column("documents",
                  sa.Column("folder_id", sa.String(length=36), nullable=True))
    op.create_index("ix_documents_folder_id", "documents", ["folder_id"])
    op.add_column("documents",
                  sa.Column("sheet_data", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "sheet_data")
    op.drop_index("ix_documents_folder_id", table_name="documents")
    op.drop_column("documents", "folder_id")
    op.drop_table("document_folders")
