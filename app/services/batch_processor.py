import asyncio
from datetime import datetime
from typing import List

from sqlmodel import Session, select

from app.db.database import engine
from app.models.financial import BatchIngestion, Transaction
from app.services.ai_extraction import (
    DEFAULT_NAME_FROM,
    ExtractionError,
    extract_transaction_data,
)
from app.services.file_handler import compute_sha256, remove_upload_file


async def process_batch(batch_id: int, file_paths: List[str], tenant_id: str, id_from_account: int):
    """
    Procesamiento asíncrono en segundo plano para lotes de archivos.

    Los archivos cargados se eliminan al terminar de procesarlos, incluso si
    la extracción o el lote fallan.
    """
    try:
        # En BackgroundTasks estamos en otro contexto, necesitamos nuestra propia sesión
        with Session(engine) as session:
            batch = session.get(BatchIngestion, batch_id)
            if not batch:
                return

            total_processed = 0
            total_failed = 0

            for file_path in file_paths:
                try:
                    file_hash = await asyncio.to_thread(compute_sha256, file_path)

                    # Dedup por archivo
                    existing = session.exec(
                        select(Transaction).where(
                            Transaction.tenant_id == tenant_id,
                            Transaction.source_hash == file_hash,
                            Transaction.is_active == True,
                        )
                    ).first()
                    if existing:
                        total_processed += 1
                        continue

                    extraction = await extract_transaction_data(file_path, session, tenant_id)

                    # Dedup por referencia del comprobante
                    if extraction.source_reference:
                        duplicate = session.exec(
                            select(Transaction).where(
                                Transaction.tenant_id == tenant_id,
                                Transaction.source_reference == extraction.source_reference,
                                Transaction.is_active == True,
                            )
                        ).first()
                        if duplicate:
                            total_processed += 1
                            continue

                    new_tx = Transaction(
                        amount=extraction.amount,
                        date=extraction.date,
                        name_destination=extraction.name_destination,
                        name_from=extraction.name_from or DEFAULT_NAME_FROM,
                        description=extraction.description,
                        transaction_type=extraction.transaction_type,
                        payment_method=extraction.payment_method,
                        concept_raw=extraction.concept_raw,
                        destination_key=extraction.destination_key,
                        destination_entity=extraction.destination_entity,
                        cost=extraction.cost,
                        source_platform=extraction.source_platform,
                        source_reference=extraction.source_reference,
                        source_hash=file_hash,
                        extraction_confidence=extraction.confidence,
                        raw_extraction=extraction.raw_response,
                        source="bulk",
                        original_file_path=None,
                        status="PendingReview",
                        batch_id=batch_id,
                        id_from_account=extraction.suggested_from_account_id or id_from_account,
                        id_destination_account=extraction.suggested_destination_account_id,
                        category_id=extraction.suggested_category_id,
                        tenant_id=tenant_id,
                    )
                    session.add(new_tx)
                    total_processed += 1
                except ExtractionError as exc:
                    print(f"Extracción fallida para {file_path}: {exc}")
                    total_failed += 1
                except Exception as exc:
                    print(f"Error procesando {file_path}: {exc}")
                    total_failed += 1
                finally:
                    await asyncio.to_thread(remove_upload_file, file_path)

            # Actualizar estado del lote
            batch.total_processed = total_processed
            batch.total_failed = total_failed
            batch.status = "Completed" if total_failed == 0 else "PartiallyCompleted"
            if total_failed == len(file_paths) and len(file_paths) > 0:
                batch.status = "Failed"
            batch.completed_at = datetime.utcnow()

            session.add(batch)
            session.commit()
    finally:
        for file_path in file_paths:
            remove_upload_file(file_path)
