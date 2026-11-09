"""Application configuration and environment settings."""

import os
from dotenv import load_dotenv

# Load environment variables from root or local .env
project_root_env = os.path.join(os.path.dirname(__file__), "../../.env")

if os.path.exists(project_root_env):
    load_dotenv(project_root_env, override=True)
else:
    load_dotenv(override=True)


def _int_env(name: str, default: int) -> int:
    """Integer environment variable, or default when unset; a non-integer value is reported by name."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from error


class Config:
    """Application configuration parameters and service defaults."""

    # Flask debugging for developing
    DEBUG = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'

    # Network exposure: listen on this machine only unless FLASK_HOST says otherwise (e.g. 0.0.0.0 for Docker).
    HOST = os.environ.get('FLASK_HOST', '127.0.0.1').strip() or '127.0.0.1'
    # Browser origins allowed to call the API (comma-separated).
    FRONTEND_ORIGINS = [
        o.strip().rstrip('/')
        for o in os.environ.get('FRONTEND_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000').split(',')
        if o.strip()
    ]

    # LLM settings
    LLM_API_KEY = os.environ.get('LLM_API_KEY')
    LLM_BASE_URL = os.environ.get('LLM_BASE_URL', 'https://api.openai.com/v1')
    LLM_MODEL_NAME = os.environ.get('LLM_MODEL_NAME', 'gpt-4o-mini')
    # Embedding model (same gateway/base URL as the chat model); used for requirement de-duplication.
    LLM_EMBEDDING_MODEL = os.environ.get('LLM_EMBEDDING_MODEL', 'text-embedding-3-small')

    # Zep memory settings
    ZEP_API_KEY = os.environ.get('ZEP_API_KEY')

    # File upload settings
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024
    UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), '../uploads')
    ALLOWED_EXTENSION = {'pdf', 'md', 'txt', 'docx'}

    # Document chunking settings
    DEFAULT_CHUNK_SIZE = 500
    DEFAULT_CHUNK_OVERLAP = 50

    # Oasis simulation settings
    OASIS_DEFAULT_MAX_ROUNDS = _int_env('OASIS_DEFAULT_MAX_ROUNDS', 10)
    OASIS_SIMULATION_DATA_DIR = os.path.join(os.path.dirname(__file__), '../uploads/simulations')
    SIMULATION_MIN_ROUNDS = _int_env('SIMULATION_MIN_ROUNDS', 10)
    SIMULATION_MAX_ROUNDS = _int_env('SIMULATION_MAX_ROUNDS', 50)

    @classmethod
    def validate(cls) -> list[str]:
        """Validate required configuration and return a list of error messages."""
        errors: list[str] = []
        if not cls.LLM_API_KEY:
            errors.append("Missing required environment variable: LLM_API_KEY")
        if not cls.ZEP_API_KEY:
            errors.append("Missing required environment variable: ZEP_API_KEY")
        if os.environ.get("ZEP_API_URL"):
            errors.append("Custom ZEP_API_URL is unsupported; only Zep Cloud is supported")
        if cls.SIMULATION_MIN_ROUNDS > cls.SIMULATION_MAX_ROUNDS:
            errors.append("SIMULATION_MIN_ROUNDS must not exceed SIMULATION_MAX_ROUNDS")
        if cls.DEBUG:
            import warnings
            warnings.warn("Flask DEBUG mode is enabled. Do not use in production.", RuntimeWarning, stacklevel=2)
        return errors
