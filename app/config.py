import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    minio_endpoint: str = "localhost"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket_name: str = "uploads"
    minio_secure: bool = False
    minio_port: int = 9000

    @property
    def minio_endpoint_with_port(self):
        return f"{self.minio_endpoint}:{self.minio_port}"

    class Config:
        env_file = ".env"

settings = Settings()