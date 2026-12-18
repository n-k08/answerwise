from pathlib import Path
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    data_dir: Path = Path('data')
    database_backend: str = 'supabase'
    supabase_url: str = ''
    supabase_service_key: SecretStr = SecretStr('')
    mongodb_uri: str = 'mongodb://localhost:27017'
    mongodb_database: str = 'answerwise'
    frontend_origin: str = 'http://localhost:5173'
    cookie_secure: bool = False
    gemini_api_key: SecretStr = SecretStr('')
    gemini_model: str = Field(default='gemini-3.5-flash-lite', pattern=r'^[a-zA-Z0-9._-]+$')
    ocr_confidence_threshold: float = Field(default=0.8, ge=0, le=1)
    max_upload_mb: int = Field(default=20, ge=1, le=100)
    max_pages: int = Field(default=20, ge=1, le=100)
    max_lines: int = Field(default=300, ge=1, le=2000)


settings = Settings()
