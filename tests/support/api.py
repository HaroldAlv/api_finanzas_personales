"""Helpers para peticiones HTTP repetitivas en pruebas de API."""

from tests.support.constants import AGOSTO_PDF, JPEG_BYTES


def upload_statement(client, path: str, pdf_path=AGOSTO_PDF, data: dict | None = None):
    """Sube un extracto PDF a la ruta indicada."""
    return client.post(
        path,
        files={"file": ("extracto.pdf", pdf_path.read_bytes(), "application/pdf")},
        data=data or {},
    )


def upload_smart_ingest(
    client,
    content: bytes = JPEG_BYTES,
    name: str = "comprobante.jpg",
    content_type: str = "image/jpeg",
    platform: str = "auto",
):
    """Envía un archivo al endpoint de Smart Ingestion."""
    return client.post(
        "/transactions/smart-ingest",
        files={"file": (name, content, content_type)},
        data={"platform": platform},
    )
