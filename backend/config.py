from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aws_region: str = "us-east-1"
    aws_profile: str | None = "festive-food-rescue"
    database_provider: str = "sqlite"
    dynamodb_donations_table: str = "Donations"
    dynamodb_ngos_table: str = "NGOs"
    sns_enabled: bool = False
    sns_topic_arn: str = ""
    s3_bucket_name: str = ""
    storage_provider: str = "local"
    geocoding_url: str = "https://nominatim.openstreetmap.org/search"
    bedrock_model_id: str = ""
    food_ai_provider: str = "mock"
    frontend_origin: str = "http://localhost:5173"
    max_image_size_mb: int = Field(default=10, ge=1, le=50)


settings = Settings()
