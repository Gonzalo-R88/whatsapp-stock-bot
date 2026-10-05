"""Conexion a la base de datos (SQLAlchemy)."""

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import get_settings

_settings = get_settings()

if not _settings.DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL no esta configurada. Copia .env.example a .env y completala."
    )

# pool_pre_ping evita errores por conexiones muertas (comun con el pooler de Supabase).
engine = create_engine(_settings.DATABASE_URL, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """Dependencia de FastAPI: entrega una sesion y la cierra al terminar."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
