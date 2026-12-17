"""mention classes, entity resolution details and citation verification

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-17 18:40:00
"""
import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('brand_mentions', sa.Column('mention_class', sa.String(length=32), server_default='descriptive', nullable=False))
    op.add_column('brand_mentions', sa.Column('match', sa.JSON(), server_default='{}', nullable=False))
    op.add_column('citations', sa.Column('verification_status', sa.String(length=32), server_default='unchecked', nullable=False))
    op.add_column('citations', sa.Column('http_status', sa.Integer(), nullable=True))
    op.add_column('citations', sa.Column('verification', sa.JSON(), server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('citations', 'verification')
    op.drop_column('citations', 'http_status')
    op.drop_column('citations', 'verification_status')
    op.drop_column('brand_mentions', 'match')
    op.drop_column('brand_mentions', 'mention_class')
