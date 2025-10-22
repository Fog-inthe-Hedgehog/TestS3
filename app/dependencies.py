from minio import Minio
from app.config import settings

def get_minio_client() -> Minio:
    """Создание клиента MinIO"""
    client = Minio(
        endpoint=settings.minio_endpoint_with_port,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=settings.minio_secure
    )
    return client