from datetime import timedelta
from typing import List
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse
from minio import Minio
from minio.error import S3Error
import uuid
import io
from pydantic import BaseModel
from config import settings
import logging
import boto3
from botocore.client import Config
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.session import Session
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

logger = logging.getLogger(__name__)
app = FastAPI(title="MinIO FastAPI Example")

# Инициализация MinIO клиента
minio_client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_access_key,
    secret_key=settings.minio_secret_key,
    secure=settings.minio_secure
)

# Инициализация boto3 S3 клиента для генерации presigned URLs
s3_client = boto3.client(
    's3',
    endpoint_url=f"{'https' if settings.minio_secure else 'http'}://{settings.minio_endpoint}",
    aws_access_key_id=settings.minio_access_key,
    aws_secret_access_key=settings.minio_secret_key,
    config=Config(signature_version='s3v4')
)

# Базовый bucket для приложения
BUCKET_NAME = "my-app-bucket"

class Part(BaseModel):
    PartNumber: int
    ETag: str

class InitiateUploadRequest(BaseModel):
    object_name: str

class CompleteUploadRequest(BaseModel):
    object_name: str
    upload_id: str
    parts: List[Part]

class AbortUploadRequest(BaseModel):
    object_name: str
    upload_id: str

class UploadPartRequest(BaseModel):
    object_name: str
    upload_id: str
    part_number: int
    file: UploadFile

@app.on_event("startup")
async def startup_event():
    """Создание bucket при запуске приложения"""
    try:
        if not minio_client.bucket_exists(BUCKET_NAME):
            minio_client.make_bucket(BUCKET_NAME)
            print(f"Bucket '{BUCKET_NAME}' создан")
    except S3Error as e:
        print(f"Ошибка при создании bucket: {e}")

# HTML интерфейс
@app.get("/", response_class=HTMLResponse)
async def read_root():
    with open("templates1.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/api")
async def root():
    return {"message": "MinIO FastAPI Example"}

@app.post("/multipart/initiate")
def initiate_multipart_upload(request: InitiateUploadRequest):
    try:
        print(f"Initiating multipart upload for: {request.object_name}")
        upload_id = minio_client._create_multipart_upload(
            bucket_name=BUCKET_NAME,
            object_name=request.object_name,
            headers={}
        )
        print(f"Upload initiated with ID: {upload_id}")
        return {"upload_id": upload_id}
    except S3Error as err:
        print(f"Initiate error: {err}")
        raise HTTPException(status_code=500, detail=str(err))

@app.get("/multipart/presigned-urls")
def get_presigned_urls(
    object_name: str,
    upload_id: str,
    parts_count: int
):
    """Генерация presigned URLs для загрузки частей файла используя botocore"""
    try:
        print(f"Generating presigned URLs for: {object_name}, upload_id: {upload_id}, parts: {parts_count}")
        presigned_urls = []

        # Получаем endpoint URL
        endpoint = settings.minio_endpoint
        secure = settings.minio_secure
        protocol = "https" if secure else "http"
        host = endpoint if "://" in endpoint else f"{protocol}://{endpoint}"

        # Формируем базовый URL без подписи
        base_url = f"{host}/{BUCKET_NAME}/{object_name}"

        for part_number in range(1, parts_count + 1):
            # Добавляем query параметры для multipart upload
            query_params = {
                'uploadId': upload_id,
                'partNumber': str(part_number)
            }

            # Формируем URL с параметрами
            url = base_url + '?' + urlencode(query_params)

            # Парсим URL для подписи
            parsed_url = urlparse(url)

            # Создаем AWS запрос для подписи
            request = AWSRequest(
                method='PUT',
                url=url
            )

            # Создаем credentials для подписи
            from botocore.credentials import Credentials
            credentials = Credentials(
                access_key=settings.minio_access_key,
                secret_key=settings.minio_secret_key
            )
            signer = SigV4Auth(credentials, 's3', 'us-east-1')

            # Подписываем запрос
            signer.add_auth(request)

            # Получаем подписанный URL
            signed_url = request.url

            presigned_urls.append({
                "part_number": part_number,
                "url": signed_url
            })

        print(f"Generated {len(presigned_urls)} presigned URLs")
        return {"presigned_urls": presigned_urls}
    except Exception as err:
        print(f"Presigned URLs error: {err}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(err))

@app.post("/multipart/upload-part")
async def upload_part(
    object_name: str,
    upload_id: str,
    part_number: int,
    file: UploadFile = File(...)
):
    """Загрузка одной части через сервер (решает проблему с CORS и ETag)"""
    try:
        print(f"Uploading part {part_number} for {object_name}")

        # Читаем данные части
        file_content = await file.read()

        # Валидация размера части (минимум 5MB кроме последней части)
        if len(file_content) < 5 * 1024 * 1024 and len(file_content) > 0:
            print(f"Warning: Part {part_number} is smaller than 5MB ({len(file_content)} bytes)")

        # Загружаем часть через MinIO клиент
        etag = minio_client._upload_part(
            bucket_name=BUCKET_NAME,
            object_name=object_name,
            upload_id=upload_id,
            part_number=part_number,
            data=io.BytesIO(file_content),
            headers={}
        )

        print(f"Part {part_number} uploaded successfully, ETag: {etag}")
        return {
            "PartNumber": part_number,
            "ETag": etag
        }

    except S3Error as err:
        print(f"Upload part error: {err}")
        raise HTTPException(status_code=500, detail=str(err))
    except Exception as err:
        print(f"Unexpected error in upload_part: {err}")
        raise HTTPException(status_code=500, detail=str(err))

@app.post("/multipart/complete")
def complete_multipart_upload(request: CompleteUploadRequest):
    try:
        print(f"Completing upload: {request.upload_id}")
        print(f"Parts received: {request.parts}")

        # Сортируем части по номеру
        sorted_parts = sorted(request.parts, key=lambda x: x.PartNumber)

        # Форматируем части для MinIO
        parts_info = {
            "Parts": [{"PartNumber": p.PartNumber, "ETag": p.ETag} for p in sorted_parts]
        }

        result = minio_client._complete_multipart_upload(
            bucket_name=BUCKET_NAME,
            object_name=request.object_name,
            upload_id=request.upload_id,
            parts_info=parts_info
        )

        print("Upload completed successfully")
        return {"message": "Multipart upload completed", "result": str(result)}
    except S3Error as err:
        print(f"Complete error: {err}")
        # Если основная попытка не удалась, возвращаем ошибку
        raise HTTPException(status_code=500, detail=f"Complete error: {err}")

@app.post("/multipart/abort")
def abort_multipart_upload(request: AbortUploadRequest):
    try:
        print(f"Aborting upload: {request.upload_id}")
        minio_client._abort_multipart_upload(
            bucket_name=BUCKET_NAME,
            object_name=request.object_name,
            upload_id=request.upload_id
        )
        print("Upload aborted successfully")
        return {"message": "Multipart upload aborted"}
    except S3Error as err:
        print(f"Abort error: {err}")
        raise HTTPException(status_code=500, detail=str(err))

#
@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """Загрузка файла в MinIO"""
    try:

        original_filename = file.filename

        # Читаем содержимое файла
        file_content = await file.read()

        # Загружаем в MinIO с оригинальным именем
        minio_client.put_object(
            bucket_name=BUCKET_NAME,
            object_name=original_filename,
            data=io.BytesIO(file_content),
            length=len(file_content),
            content_type=file.content_type
        )

        return {
            "filename": original_filename,
            "original_name": file.filename,
            "message": "Файл успешно загружен"
        }

    except S3Error as e:
        raise HTTPException(status_code=500, detail=f"Ошибка MinIO: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка загрузки: {e}")

@app.get("/files")
async def list_files():
    """Список всех файлов в bucket"""
    try:
        objects = minio_client.list_objects(BUCKET_NAME)
        files = []
        for obj in objects:
            files.append({
                "name": obj.object_name,
                "size": obj.size,
                "last_modified": obj.last_modified
            })
        return {"files": files}
    except S3Error as e:
        raise HTTPException(status_code=500, detail=f"Ошибка MinIO: {e}")

@app.get("/download/{filename}")
async def download_file(filename: str):
    """Скачивание файла из MinIO"""
    try:
        response = minio_client.get_object(BUCKET_NAME, filename)
        file_content = response.read()
        response.close()
        response.release_conn()

        return {
            "filename": filename,
            "content": file_content,
            "content_type": "application/octet-stream"
        }
    except S3Error as e:
        raise HTTPException(status_code=404, detail="Файл не найден")

@app.delete("/files/{filename}")
async def delete_file(filename: str):
    """Удаление файла из MinIO"""
    try:
        minio_client.remove_object(BUCKET_NAME, filename)
        return {"message": f"Файл {filename} удален"}
    except S3Error as e:
        raise HTTPException(status_code=404, detail="Файл не найден")

@app.get("/presigned-url/{filename}")
async def get_presigned_url(filename: str, expires: int = 3600):
    """Генерация presigned URL для временного доступа к файлу"""
    try:
        url = minio_client.presigned_get_object(
            BUCKET_NAME,
            filename,
            expires=expires
        )
        return {"url": url}
    except S3Error as e:
        raise HTTPException(status_code=404, detail="Файл не найден")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)