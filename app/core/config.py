import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_BASE_DIR = Path(__file__).resolve().parent.parent.parent
_ENV_PATH = _BASE_DIR / ".env"

class Settings(BaseSettings):
    # JWT Settings (Shared with API Gateway)
    JWT_SECRET_KEY: str = ""  # Set via .env
    JWT_ALGORITHM: str = "HS256"
    
    # Database Settings
    DATABASE_URL: str = "sqlite:///./app/data/personal_finances.db"
    
    # AI Settings
    #AI_PROVIDER: str = "openai"       # "openai" | "nvidia" | "ollama" | "gemini"
    AI_PROVIDER: str = "nvidia"       # "openai" | "nvidia" | "ollama" | "gemini"

    OPENAI_API_KEY: str = ""  # Set via .env
    OPENAI_MODEL: str = "gpt-4o-mini"
    NVIDIA_API_KEY: str = ""  # Set via .env
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_MODEL: str = "nvidia/nemotron-3-ultra-550b-a55b"
    NVIDIA_VISION_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llava"
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    GEMINI_API_KEY: str = ""  # Set via .env

    # File Upload Settings
    MAX_FILE_SIZE_MB: int = 10
    UPLOAD_DIR: str = "./app/data/uploads"

    USE_MARKITDOWN: bool = True
    MARKITDOWN_MIN_CHARS: int = 50

    # Contraseña de los extractos PDF (se configura en .env, nunca en el repo)
    STATEMENT_PASSWORD: str = ""

    # Llaves de cuentas propias (Nequi/Nu/etc.) para no confundirlas con terceros.
    # Separadas por coma. Se comparan normalizadas (sin espacios ni guiones).
    OWN_ACCOUNT_KEYS: str = "3222450443,@HAB909"
    
    model_config = SettingsConfigDict(env_file=str(_ENV_PATH), env_file_encoding="utf-8", extra="ignore")

settings = Settings()
