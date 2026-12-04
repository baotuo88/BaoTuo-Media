import os
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy.exc import ArgumentError
from sqlalchemy.engine import make_url


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)
    database_url: SecretStr
    db_health_timeout: float = Field(default=3, gt=0, le=30)
    public_origin: str = 'http://localhost:8096'

    @field_validator('public_origin')
    @classmethod
    def validate_origin(cls, value: str) -> str:
        url = urlsplit(value)
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or url.path not in ('', '/') or url.scheme not in ('https', 'http')
                or (url.scheme == 'http' and url.hostname not in ('localhost', '127.0.0.1', '::1'))):
            raise ValueError('PUBLIC_BASE_URL must be an HTTPS origin or loopback HTTP origin')
        return value.rstrip('/')

    @field_validator('database_url')
    @classmethod
    def async_postgres_only(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError('Invalid DATABASE_URL') from None
        if url.drivername != 'postgresql+asyncpg' or not url.database:
            raise ValueError('DATABASE_URL must identify a PostgreSQL database using asyncpg')
        return value

    @classmethod
    def from_env(cls) -> 'Settings':
        from app.bootstrap import load_environment
        load_environment()
        if not os.environ.get('DATABASE_URL'):
            raise RuntimeError('DATABASE_URL is required')
        return cls.model_validate({
            'database_url': os.environ['DATABASE_URL'],
            'db_health_timeout': os.getenv('DB_HEALTH_TIMEOUT', '3'),
            'public_origin': os.getenv('PUBLIC_BASE_URL', 'http://localhost:8096'),
        })
