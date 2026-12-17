"""Constantes compartidas por la suite de pruebas."""

from pathlib import Path

TEST_TENANT = "test-tenant"
OTHER_TENANT = "otro-tenant"

OWN_PHONE = "3222450443"
OWN_ALIAS = "@HAB909"

REPO_ROOT = Path(__file__).resolve().parents[2]
STATEMENTS_DIR = REPO_ROOT / "docs" / "assets" / "extractos"
AGOSTO_PDF = STATEMENTS_DIR / "Ago 01, 2026.pdf"
JUNIO_PDF = STATEMENTS_DIR / "BCS_BOL01_20260630_010_000000007076.PDF"

JPEG_BYTES = b"\xff\xd8\xff\xe0comprobante-falso-para-dedup"
TEST_USER_FULL_NAME = "Usuario de Prueba"
