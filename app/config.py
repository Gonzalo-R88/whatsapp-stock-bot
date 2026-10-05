"""Configuracion centralizada cargada desde variables de entorno.

Nunca hardcodear credenciales. Usar el archivo .env (ver .env.example).
"""

import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


def _as_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "si", "on")


class Settings:
    """Configuracion de la aplicacion."""

    def __init__(self) -> None:
        # Base de datos
        self.DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
        self.DIRECT_URL = os.getenv("DIRECT_URL", "").strip()

        # IA (Gemini)
        self.GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
        self.GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest").strip()
        self.GEMINI_TIMEOUT_SECONDS = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "12"))

        # Twilio / WhatsApp
        self.TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        self.TWILIO_VALIDATE_SIGNATURE = _as_bool(
            os.getenv("TWILIO_VALIDATE_SIGNATURE", "true"), default=True
        )

        # Limites de procesamiento
        self.IMAGE_TIMEOUT_SECONDS = int(os.getenv("IMAGE_TIMEOUT_SECONDS", "10"))
        self.MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(5 * 1024 * 1024)))
        self.MAX_REPLY_CHARS = int(os.getenv("MAX_REPLY_CHARS", "1500"))

    @property
    def migration_url(self) -> str:
        """URL para migraciones: usa la conexion directa si esta disponible."""
        return self.DIRECT_URL or self.DATABASE_URL

    def missing_required(self) -> list[str]:
        """Devuelve la lista de variables criticas que faltan."""
        missing = []
        if not self.DATABASE_URL:
            missing.append("DATABASE_URL")
        if not self.GEMINI_API_KEY:
            missing.append("GEMINI_API_KEY")
        return missing

    def validate(self) -> None:
        """Falla rapido si falta configuracion critica."""
        missing = self.missing_required()
        if missing:
            raise RuntimeError(
                "Faltan variables de entorno obligatorias: "
                + ", ".join(missing)
                + ". Copia .env.example a .env y completalas."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
