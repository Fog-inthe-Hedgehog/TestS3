import time
from minio import Minio
from minio.error import S3Error
from app.config import settings

def init_minio():
    """Инициализация MinIO - создание бакета и проверка подключения"""
    max_retries = 10
    delay = 3

    for attempt in range(max_retries):
        try:
            print(f"🔄 Attempt {attempt + 1}/{max_retries} to connect to MinIO...")

            client = Minio(
                endpoint=settings.minio_endpoint_with_port,
                access_key=settings.minio_access_key,
                secret_key=settings.minio_secret_key,
                secure=settings.minio_secure
            )

            # Проверяем подключение, пытаясь получить список бакетов
            buckets = client.list_buckets()
            print("✅ Successfully connected to MinIO")

            # Создаем бакет если не существует
            if not client.bucket_exists(settings.minio_bucket_name):
                client.make_bucket(settings.minio_bucket_name)
                print(f"✅ Bucket '{settings.minio_bucket_name}' created")
            else:
                print(f"✅ Bucket '{settings.minio_bucket_name}' already exists")

            return True

        except S3Error as e:
            if e.code == "SignatureDoesNotMatch":
                print(f"❌ Signature error: Check your credentials")
                return False
            elif e.code == "InvalidAccessKeyId":
                print(f"❌ Invalid access key")
                return False
            else:
                print(f"⚠️ MinIO S3Error: {e} - retrying...")
                time.sleep(delay)

        except Exception as e:
            print(f"⚠️ Connection error: {e} - retrying...")
            time.sleep(delay)

    print("❌ Failed to connect to MinIO after all retries")
    return False

if __name__ == "__main__":
    init_minio()