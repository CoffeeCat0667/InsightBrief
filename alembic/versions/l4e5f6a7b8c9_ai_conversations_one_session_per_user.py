"""ai_conversations: one session per user

Revision ID: l4e5f6a7b8c9
Revises: k3d4e5f6a7b8
"""
from alembic import op
import sqlalchemy as sa

revision = "l4e5f6a7b8c9"
down_revision = "k3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_ai_conversations_user_session", "ai_conversations", type_="unique")
    op.create_unique_constraint("uq_ai_conversations_username", "ai_conversations", ["username"])


def downgrade() -> None:
    op.drop_constraint("uq_ai_conversations_username", "ai_conversations", type_="unique")
    op.create_unique_constraint("uq_ai_conversations_user_session", "ai_conversations", ["username", "session_id"])
