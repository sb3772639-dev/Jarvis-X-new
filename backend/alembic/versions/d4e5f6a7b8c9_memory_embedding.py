"""Memory embeddings — nullable embedding column on memory_entries.

Semantic recall ranks stored memories by cosine similarity when a
GEMINI_API_KEY is configured; NULL means keyword fallback.

Revision ID: d4e5f6a7b8c9
Revises: b8c9d0e1f2a3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "memory_entries",
        sa.Column("embedding", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("memory_entries", "embedding")
