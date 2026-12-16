"""modulo_c_reconciliation_infrastructure

Fase 0: infraestructura del Módulo C.

- ``category.type`` (expense | income | transfer)
- columnas genéricas de extracción en ``transaction``
- tablas de beneficiarios (payee, payeekey, payeerule)
- tablas de categorización aprendida (conceptmemory, categorizationrule)
- tablas de extractos (bankstatement, bankmovement)

Revision ID: c3a7f1b2d4e8
Revises: 9a019dcffc7e
Create Date: 2026-11-25

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'c3a7f1b2d4e8'
down_revision: Union[str, Sequence[str], None] = '9a019dcffc7e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_CATEGORIES = [
    ("Hogar", "expense"),
    ("Aseo", "expense"),
    ("Préstamos", "expense"),
    ("Deudas", "expense"),
    ("Salario", "income"),
    ("Intereses", "income"),
    ("Otros ingresos", "income"),
    ("Transferencias internas", "transfer"),
]


def upgrade() -> None:
    """Upgrade schema."""
    # ── 1. Categorías: nuevo campo type ─────────────────────────────────
    op.add_column(
        'category',
        sa.Column(
            'type',
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default='expense',
        ),
    )
    op.create_index(op.f('ix_category_type'), 'category', ['type'], unique=False)

    # ── 2. Beneficiarios ───────────────────────────────────────────────
    op.create_table(
        'payee',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('is_loan', sa.Boolean(), nullable=False),
        sa.Column('default_category_id', sa.Integer(), nullable=True),
        sa.Column('default_auto', sa.Boolean(), nullable=False),
        sa.Column('notes', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(['default_category_id'], ['category.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_payee_tenant_id'), 'payee', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_payee_name'), 'payee', ['name'], unique=False)

    op.create_table(
        'payeekey',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('payee_id', sa.Integer(), nullable=False),
        sa.Column('value', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(['payee_id'], ['payee.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'value', name='uq_payeekey_tenant_value'),
    )
    op.create_index(op.f('ix_payeekey_tenant_id'), 'payeekey', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_payeekey_value'), 'payeekey', ['value'], unique=False)

    op.create_table(
        'payeerule',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('payee_id', sa.Integer(), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column('amount_min', sa.Float(), nullable=True),
        sa.Column('amount_max', sa.Float(), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['payee_id'], ['payee.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['category_id'], ['category.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_payeerule_tenant_id'), 'payeerule', ['tenant_id'], unique=False)

    # ── 3. Categorización aprendida ────────────────────────────────────
    op.create_table(
        'conceptmemory',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('concept_normalized', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column('times_used', sa.Integer(), nullable=False),
        sa.Column('last_used', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['category_id'], ['category.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'concept_normalized', name='uq_conceptmemory_tenant_concept'),
    )
    op.create_index(op.f('ix_conceptmemory_tenant_id'), 'conceptmemory', ['tenant_id'], unique=False)
    op.create_index(
        op.f('ix_conceptmemory_concept_normalized'),
        'conceptmemory',
        ['concept_normalized'],
        unique=False,
    )

    op.create_table(
        'categorizationrule',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('keyword', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column('priority', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['category_id'], ['category.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_categorizationrule_tenant_id'), 'categorizationrule', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_categorizationrule_keyword'), 'categorizationrule', ['keyword'], unique=False)

    # ── 4. Extractos y movimientos ─────────────────────────────────────
    op.create_table(
        'bankstatement',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('period_start', sa.DateTime(), nullable=False),
        sa.Column('period_end', sa.DateTime(), nullable=False),
        sa.Column('opening_balance', sa.Float(), nullable=False),
        sa.Column('closing_balance', sa.Float(), nullable=False),
        sa.Column('total_debits', sa.Float(), nullable=False),
        sa.Column('total_credits', sa.Float(), nullable=False),
        sa.Column('interest_amount', sa.Float(), nullable=False),
        sa.Column('account_number_masked', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('source_format', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('original_file_path', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('password_protected', sa.Boolean(), nullable=False),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('movement_count', sa.Integer(), nullable=False),
        sa.Column('error_message', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('processed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['account_id'], ['account.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_bankstatement_tenant_id'), 'bankstatement', ['tenant_id'], unique=False)

    op.create_table(
        'bankmovement',
        sa.Column('tenant_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('statement_id', sa.Integer(), nullable=False),
        sa.Column('movement_date', sa.DateTime(), nullable=False),
        sa.Column('description', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('bank_reference', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('place', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('amount', sa.Float(), nullable=False),
        sa.Column('direction', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('balance_after', sa.Float(), nullable=True),
        sa.Column('raw_text', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('payee_key', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('payee_name', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('entity', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('subtype', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('match_status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('matched_transaction_id', sa.Integer(), nullable=True),
        sa.Column('match_score', sa.Float(), nullable=True),
        sa.Column('match_signals', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['statement_id'], ['bankstatement.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['matched_transaction_id'], ['transaction.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_bankmovement_tenant_id'), 'bankmovement', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_bankmovement_movement_date'), 'bankmovement', ['movement_date'], unique=False)
    op.create_index(op.f('ix_bankmovement_payee_key'), 'bankmovement', ['payee_key'], unique=False)
    op.create_index(
        'ix_bankmovement_statement_status',
        'bankmovement',
        ['statement_id', 'match_status'],
        unique=False,
    )

    # ── 5. Columnas genéricas en transaction ───────────────────────────
    # Se usa ADD COLUMN directo (SQLite) para no recrear la tabla y conservar
    # los constraints existentes, que no tienen nombre.
    op.add_column('transaction', sa.Column('concept_raw', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column('transaction', sa.Column('destination_key', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column('transaction', sa.Column('destination_entity', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column('transaction', sa.Column('cost', sa.Float(), nullable=True))
    op.add_column('transaction', sa.Column('source_platform', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column('transaction', sa.Column('source_reference', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column('transaction', sa.Column('source_hash', sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    # payee_id se declara en el modelo como relación lógica (sin FK en SQLite),
    # porque el motor no aplica FKs por defecto y recrear la tabla con datos
    # sería un riesgo innecesario.
    op.add_column('transaction', sa.Column('payee_id', sa.Integer(), nullable=True))
    op.add_column('transaction', sa.Column('extraction_confidence', sa.Float(), nullable=True))
    op.add_column('transaction', sa.Column('raw_extraction', sa.JSON(), nullable=True))
    op.add_column(
        'transaction',
        sa.Column(
            'reconciliation_status',
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default='unmatched',
        ),
    )

    op.create_index('ix_transaction_destination_key', 'transaction', ['destination_key'], unique=False)
    op.create_index('ix_transaction_source_reference', 'transaction', ['source_reference'], unique=False)
    op.create_index('ix_transaction_source_hash', 'transaction', ['source_hash'], unique=False)
    op.create_index('ix_transaction_reconciliation_status', 'transaction', ['reconciliation_status'], unique=False)
    op.create_index('ix_transaction_tenant_date', 'transaction', ['tenant_id', 'date'], unique=False)
    op.create_index(
        'ix_transaction_tenant_from_account',
        'transaction',
        ['tenant_id', 'id_from_account'],
        unique=False,
    )

    # ── 6. Categorías nuevas ───────────────────────────────────────────
    bind = op.get_bind()
    existing = {row[0] for row in bind.execute(sa.text("SELECT name FROM category"))}
    for name, type_ in NEW_CATEGORIES:
        if name not in existing:
            bind.execute(
                sa.text(
                    "INSERT INTO category (name, description, type) "
                    "VALUES (:name, :description, :type)"
                ),
                {"name": name, "description": "Categoría base generada por seed.", "type": type_},
            )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_transaction_tenant_from_account', table_name='transaction')
    op.drop_index('ix_transaction_tenant_date', table_name='transaction')
    op.drop_index('ix_transaction_reconciliation_status', table_name='transaction')
    op.drop_index('ix_transaction_source_hash', table_name='transaction')
    op.drop_index('ix_transaction_source_reference', table_name='transaction')
    op.drop_index('ix_transaction_destination_key', table_name='transaction')

    for column in [
        'reconciliation_status',
        'raw_extraction',
        'extraction_confidence',
        'payee_id',
        'source_hash',
        'source_reference',
        'source_platform',
        'cost',
        'destination_entity',
        'destination_key',
        'concept_raw',
    ]:
        op.drop_column('transaction', column)

    op.drop_index('ix_bankmovement_statement_status', table_name='bankmovement')
    op.drop_index(op.f('ix_bankmovement_payee_key'), table_name='bankmovement')
    op.drop_index(op.f('ix_bankmovement_movement_date'), table_name='bankmovement')
    op.drop_index(op.f('ix_bankmovement_tenant_id'), table_name='bankmovement')
    op.drop_table('bankmovement')

    op.drop_index(op.f('ix_bankstatement_tenant_id'), table_name='bankstatement')
    op.drop_table('bankstatement')

    op.drop_index(op.f('ix_categorizationrule_keyword'), table_name='categorizationrule')
    op.drop_index(op.f('ix_categorizationrule_tenant_id'), table_name='categorizationrule')
    op.drop_table('categorizationrule')

    op.drop_index(op.f('ix_conceptmemory_concept_normalized'), table_name='conceptmemory')
    op.drop_index(op.f('ix_conceptmemory_tenant_id'), table_name='conceptmemory')
    op.drop_table('conceptmemory')

    op.drop_index(op.f('ix_payeerule_tenant_id'), table_name='payeerule')
    op.drop_table('payeerule')

    op.drop_index(op.f('ix_payeekey_value'), table_name='payeekey')
    op.drop_index(op.f('ix_payeekey_tenant_id'), table_name='payeekey')
    op.drop_table('payeekey')

    op.drop_index(op.f('ix_payee_name'), table_name='payee')
    op.drop_index(op.f('ix_payee_tenant_id'), table_name='payee')
    op.drop_table('payee')

    op.drop_index(op.f('ix_category_type'), table_name='category')
    op.drop_column('category', 'type')
