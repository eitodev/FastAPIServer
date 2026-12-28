from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    jwt_secret_key: SecretStr
    access_token_expire_minutes: int = 30
    app_env: str = "production"
    synthetic_data_enabled: bool = False
    demo_mode: bool = False
    demo_showcase_username: str | None = None
    demo_viewer_username: str | None = None
    demo_login_rate_limit: int = 30
    demo_login_rate_window_seconds: int = 60
    demo_max_created_players: int = 100
    demo_max_created_admins: int = 50
    demo_max_created_roles: int = 50
    demo_max_created_items: int = 100
    demo_max_created_currencies: int = 50
    demo_max_created_documents: int = 100

    @field_validator("app_env")
    @classmethod
    def normalize_app_env(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not normalized:
            raise ValueError("APP_ENV cannot be blank")
        return normalized

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET_KEY must contain at least 32 characters")
        return value

    @field_validator("demo_showcase_username", "demo_viewer_username")
    @classmethod
    def normalize_demo_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator(
        "demo_login_rate_limit",
        "demo_login_rate_window_seconds",
        "demo_max_created_players",
        "demo_max_created_admins",
        "demo_max_created_roles",
        "demo_max_created_items",
        "demo_max_created_currencies",
        "demo_max_created_documents",
    )
    @classmethod
    def validate_positive_demo_limit(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Demo limits must be positive")
        return value

    @field_validator("access_token_expire_minutes")
    @classmethod
    def validate_token_expiry(cls, value: int) -> int:
        if not 1 <= value <= 1440:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and 1440")
        return value

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
