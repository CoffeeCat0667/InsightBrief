"""add event_chains and event_chain_articles

Revision ID: j2c3d4e5f6a7
Revises: i1a2b3c4d5e6
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "j2c3d4e5f6a7"
down_revision = "i1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "event_chains",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("tags", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_event_chains_user_id", "event_chains", ["user_id"])

    op.create_table(
        "event_chain_articles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("chain_id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["chain_id"], ["event_chains.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["article_id"], ["articles.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chain_id", "article_id", name="uq_event_chain_articles_chain_article"),
    )
    op.create_index("ix_event_chain_articles_chain_id", "event_chain_articles", ["chain_id"])
    op.create_index("ix_event_chain_articles_article_id", "event_chain_articles", ["article_id"])


def downgrade() -> None:
    op.drop_index("ix_event_chain_articles_article_id", table_name="event_chain_articles")
    op.drop_index("ix_event_chain_articles_chain_id", table_name="event_chain_articles")
    op.drop_table("event_chain_articles")
    op.drop_index("ix_event_chains_user_id", table_name="event_chains")
    op.drop_table("event_chains")
