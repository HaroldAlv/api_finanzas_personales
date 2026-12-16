"""bankstatement_source_hash

Guardar el SHA-256 del PDF del extracto para que la importación sea idempotente
(aunque el archivo se suba dos veces o cambie la ruta temporal).

Revision ID: 4d8e2f6a1b9c
Revises: c3a7f1b2d4e8
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '4d8e2f6a1b9c'
down_revision: Union[str, Sequence[str], None] = 'c3a7f1b2d4e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'bankstatement',
        sa.Column('source_hash', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )
    op.create_index(
        op.f('ix_bankstatement_source_hash'),
        'bankstatement',
        ['source_hash'],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_bankstatement_source_hash'), table_name='bankstatement')
    op.drop_column('bankstatement', 'source_hash')
