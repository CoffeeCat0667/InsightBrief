"""add ai_conversations

Revision ID: k3d4e5f6a7b8
Revises: j2c3d4e5f6a7
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "k3d4e5f6a7b8"
down_revision = "j2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_conversations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("system_prompt", sa.Text(), nullable=True),
        sa.Column("raw_context", postgresql.JSONB(), nullable=True),
        sa.Column("compressed_context", postgresql.JSONB(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("compressed_token_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username", "session_id", name="uq_ai_conversations_user_session"),
    )
    op.create_index("ix_ai_conversations_username", "ai_conversations", ["username"])
    op.create_index("ix_ai_conversations_session_id", "ai_conversations", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_conversations_session_id", table_name="ai_conversations")
    op.drop_index("ix_ai_conversations_username", table_name="ai_conversations")
    op.drop_table("ai_conversations")
