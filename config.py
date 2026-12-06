from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


## Settings ##
# Loaded from the .env file (or environment variables), never written in the code or put on GitHub.
# The app refuses to start if a required setting such as SECRET_KEY is missing.
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # .env also holds ENCRYPTION_KEY, which encryption.py reads itself
        extra="ignore",
        # If a setting is missing, don't print the .env values (such as the keys) in the error
        hide_input_in_errors=True,
    )

    # Signs the login tokens. SecretStr stops it being shown if the settings are printed or logged.
    secret_key: SecretStr
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30


settings = Settings()  # type: ignore[call-arg] # Loaded from .env file
