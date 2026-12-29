"""payment_method_and_merchant_separation

- Agrega ``transaction.payment_method`` (obligatorio, default histórico 'other').
- Migra las cuentas ``account.type = 'merchant'`` a ``payee.kind = 'merchant'``
  por tenant, conservando las referencias históricas de transacciones.
- Elimina las cuentas de comercios de ``account``.

Revision ID: b7c8d9e0f1a2
Revises: 4d8e2f6a1b9c
Create Date: 2026-12-23

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'b7c8d9e0f1a2'
down_revision: Union[str, Sequence[str], None] = '4d8e2f6a1b9c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _find_or_create_merchant_payee(bind, tenant_id, name: str) -> int:
    params = {"tenant_id": tenant_id, "name": name}
    payee_id = bind.execute(
        sa.text(
            "SELECT id FROM payee "
            "WHERE tenant_id IS :tenant_id AND lower(name) = lower(:name) "
            "AND kind = 'merchant' ORDER BY id LIMIT 1"
        ),
        params,
    ).scalar()

    if payee_id is not None:
        return payee_id

    payee_table = sa.table(
        "payee",
        sa.column("tenant_id", sqlmodel.sql.sqltypes.AutoString()),
        sa.column("is_active", sa.Boolean()),
        sa.column("name", sqlmodel.sql.sqltypes.AutoString()),
        sa.column("kind", sqlmodel.sql.sqltypes.AutoString()),
        sa.column("is_loan", sa.Boolean()),
        sa.column("default_category_id", sa.Integer()),
        sa.column("default_auto", sa.Boolean()),
        sa.column("notes", sqlmodel.sql.sqltypes.AutoString()),
    )
    bind.execute(
        payee_table.insert().values(
            tenant_id=tenant_id,
            is_active=True,
            name=name,
            kind="merchant",
            is_loan=False,
            default_category_id=None,
            default_auto=False,
            notes=None,
        )
    )
    return bind.execute(
        sa.text(
            "SELECT id FROM payee "
            "WHERE tenant_id IS :tenant_id AND lower(name) = lower(:name) "
            "AND kind = 'merchant' ORDER BY id LIMIT 1"
        ),
        params,
    ).scalar()


def upgrade() -> None:
    """Upgrade schema and migrate merchant accounts to payees."""
    # ── 1. Medio de pago en transacciones ──────────────────────────────
    op.add_column(
        'transaction',
        sa.Column(
            'payment_method',
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default='other',
        ),
    )
    op.create_index(
        op.f('ix_transaction_payment_method'),
        'transaction',
        ['payment_method'],
        unique=False,
    )

    bind = op.get_bind()

    # ── 2. Migrar cuentas de comercios a payees ────────────────────────
    merchant_accounts = bind.execute(
        sa.text("SELECT id, name FROM account WHERE type = 'merchant'")
    ).fetchall()
    if not merchant_accounts:
        return

    # Tenants existentes para sembrar el catálogo base de comercios.
    tenant_ids = set()
    for table in ('"transaction"', "fixedincome", "batchingestion", "debt"):
        rows = bind.execute(
            sa.text(f"SELECT DISTINCT tenant_id FROM {table} WHERE tenant_id IS NOT NULL")
        ).fetchall()
        tenant_ids.update(row[0] for row in rows if row[0] is not None)

    for account_id, account_name in merchant_accounts:
        # Referencias con tenant nulo (casos históricos anómalos).
        has_null_tenant = bind.execute(
            sa.text(
                'SELECT 1 FROM "transaction" WHERE tenant_id IS NULL '
                "AND (id_from_account = :account_id OR id_destination_account = :account_id) LIMIT 1"
            ),
            {"account_id": account_id},
        ).scalar()

        for tenant_id in tenant_ids:
            _find_or_create_merchant_payee(bind, tenant_id, account_name)

        if has_null_tenant:
            _find_or_create_merchant_payee(bind, None, account_name)

        # Transacciones con destino al comercio -> payee_id y cuenta destino nula.
        transactions = bind.execute(
            sa.text(
                'SELECT id, tenant_id FROM "transaction" '
                "WHERE id_destination_account = :account_id"
            ),
            {"account_id": account_id},
        ).fetchall()
        for tx_id, tenant_id in transactions:
            payee_id = _find_or_create_merchant_payee(bind, tenant_id, account_name)
            bind.execute(
                sa.text(
                    'UPDATE "transaction" SET payee_id = :payee_id, '
                    "id_destination_account = NULL WHERE id = :tx_id"
                ),
                {"payee_id": payee_id, "tx_id": tx_id},
            )

        # Transacciones cuyo origen era un comercio: solo se limpia la FK.
        bind.execute(
            sa.text(
                'UPDATE "transaction" SET id_from_account = NULL '
                "WHERE id_from_account = :account_id"
            ),
            {"account_id": account_id},
        )

    # Si algún ingreso fijo apuntaba a un comercio, reasignarlo a una cuenta propia.
    merchant_ids = [row[0] for row in merchant_accounts]
    own_account_id = bind.execute(
        sa.text("SELECT id FROM account WHERE type <> 'merchant' ORDER BY id LIMIT 1")
    ).scalar()
    if own_account_id is not None:
        for account_id in merchant_ids:
            bind.execute(
                sa.text(
                    "UPDATE fixedincome SET id_destination_account = :own_id "
                    "WHERE id_destination_account = :merchant_id"
                ),
                {"own_id": own_account_id, "merchant_id": account_id},
            )

    # ── 3. Eliminar las cuentas de comercios ───────────────────────────
    bind.execute(sa.text("DELETE FROM account WHERE type = 'merchant'"))


def downgrade() -> None:
    """Downgrade schema (la separación de comercios no se revierte)."""
    op.drop_index(op.f('ix_transaction_payment_method'), table_name='transaction')
    op.drop_column('transaction', 'payment_method')
