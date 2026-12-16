from sqlmodel import create_engine, Session

# Registra todas las tablas en SQLModel.metadata (incluidas las del Módulo C).
import app.models  # noqa: F401

from app.core.config import settings

connect_args = {"check_same_thread": False}
engine = create_engine(settings.DATABASE_URL, echo=False, connect_args=connect_args)

def get_session():
    with Session(engine) as session:
        yield session
