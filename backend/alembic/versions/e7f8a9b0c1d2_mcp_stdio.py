"""MCP stdio columns on mcp_servers — transport + command (argv JSON).

Revision ID: e7f8a9b0c1d2
Revises: d4e5f6a7b8c9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7f8a9b0c1d2"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "mcp_servers",
        sa.Column("transport", sa.String(length=20), nullable=False,
                  server_default="http"),
    )
    op.add_column(
        "mcp_servers",
        sa.Column("command", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("mcp_servers", "command")
    op.drop_column("mcp_servers", "transport")
