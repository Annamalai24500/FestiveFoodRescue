import os
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    aws_region: str = "us-east-1"
    aws_profile: str | None = "festive-food-rescue"
    aws_bearer_token_bedrock: SecretStr | None = Field(
        default=None, validation_alias="AWS_BEARER_TOKEN_BEDROCK"
    )
    database_provider: str = "sqlite"
    dynamodb_donations_table: str = "Donations"
    dynamodb_ngos_table: str = "NGOs"
    sns_enabled: bool = False
    sns_topic_arn: str = ""
    s3_bucket_name: str = ""
    storage_provider: str = "local"
    geocoding_url: str = "https://nominatim.openstreetmap.org/search"
    bedrock_model_id: str = ""
    hf_token: SecretStr | None = Field(default=None, validation_alias="HF_TOKEN")
    hf_model_id: str = "Qwen/Qwen2.5-VL-3B-Instruct"
    hf_router_url: str = "https://router.huggingface.co/v1/chat/completions"
    moondream_api_key: SecretStr | None = Field(default=None, validation_alias="MOONDREAM_API_KEY")
    moondream_model_id: str = "moondream3.1-9B-A2B"
    moondream_api_url: str = "https://api.moondream.ai/v1/query"
    food_ai_provider: str = "mock"
    frontend_origin: str = "http://localhost:5173"
    max_image_size_mb: int = Field(default=10, ge=1, le=50)


settings = Settings()

# Boto3 reads Bedrock bearer authentication directly from the process
# environment. Settings also loads backend/.env, so expose that value to the
# SDK without putting the secret in source or logging it.
if settings.aws_bearer_token_bedrock:
    bearer_token = settings.aws_bearer_token_bedrock.get_secret_value()
    if bearer_token:
        os.environ["AWS_BEARER_TOKEN_BEDROCK"] = bearer_token
