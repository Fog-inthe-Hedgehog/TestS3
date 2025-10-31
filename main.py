from datetime import timedelta
from typing import List
from fastapi import FastAPI, UploadFile, File, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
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

# Базовый bucket для приложения
BUCKET_NAME = "my-app-bucket"

# Инициализация boto3 клиента для presigned URLs
endpoint_url = f"{'https' if settings.minio_secure else 'http'}://{settings.minio_endpoint}"
s3_client = boto3.client(
    's3',
    endpoint_url=endpoint_url,
    aws_access_key_id=settings.minio_access_key,
    aws_secret_access_key=settings.minio_secret_key,
    config=Config(signature_version='s3v4')
)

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

class PresignedUrlsRequest(BaseModel):
    object_name: str
    upload_id: str
    total_parts: int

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

@app.post("/api/multipart/initiate")
async def initiate_multipart_upload(request: InitiateUploadRequest):
    """Инициирует multipart upload и возвращает upload_id"""
    try:
        logger.info(f"Initiating multipart upload for: {request.object_name}")

        # Инициируем multipart upload через boto3
        response = s3_client.create_multipart_upload(
            Bucket=BUCKET_NAME,
            Key=request.object_name
        )
        upload_id = response['UploadId']

        logger.info(f"Upload initiated with ID: {upload_id}")
        return {
            "upload_id": upload_id,
            "object_name": request.object_name
        }
    except Exception as err:
        logger.error(f"Initiate error: {err}")
        raise HTTPException(status_code=500, detail=str(err))


@app.get("/api/multipart/presigned-urls")
async def get_presigned_urls(
    object_name: str = Query(..., description="Имя объекта для загрузки"),
    upload_id: str = Query(..., description="ID загрузки"),
    total_parts: int = Query(..., description="Общее количество частей")
):
    """Возвращает presigned URLs для загрузки каждой части файла"""
    try:
        logger.info(f"Generating presigned URLs for {total_parts} parts")

        presigned_urls = []
        for part_number in range(1, total_parts + 1):
            # Генерируем presigned URL для каждой части
            url = s3_client.generate_presigned_url(
                'upload_part',
                Params={
                    'Bucket': BUCKET_NAME,
                    'Key': object_name,
                    'UploadId': upload_id,
                    'PartNumber': part_number
                },
                ExpiresIn=3600  # URL действителен 1 час
            )
            presigned_urls.append({
                "part_number": part_number,
                "url": url
            })

        logger.info(f"Generated {len(presigned_urls)} presigned URLs")
        return {"presigned_urls": presigned_urls}

    except Exception as err:
        logger.error(f"Presigned URLs error: {err}")
        raise HTTPException(status_code=500, detail=str(err))


@app.post("/api/multipart/complete")
async def complete_multipart_upload(request: CompleteUploadRequest):
    """Завершает multipart upload, объединяя все части в один файл"""
    try:
        logger.info(f"Completing multipart upload: {request.upload_id}")

        # Конвертируем список частей в формат boto3
        parts = [{'PartNumber': part.PartNumber, 'ETag': part.ETag} for part in request.parts]

        # Завершаем multipart upload
        response = s3_client.complete_multipart_upload(
            Bucket=BUCKET_NAME,
            Key=request.object_name,
            UploadId=request.upload_id,
            MultipartUpload={'Parts': parts}
        )

        logger.info(f"Multipart upload completed: {response['ETag']}")
        return {
            "message": "Multipart upload completed successfully",
            "etag": response['ETag'],
            "location": response.get('Location', '')
        }

    except Exception as err:
        logger.error(f"Complete multipart upload error: {err}")
        raise HTTPException(status_code=500, detail=str(err))


@app.post("/api/multipart/abort")
async def abort_multipart_upload(request: AbortUploadRequest):
    """Отменяет multipart upload и удаляет все загруженные части"""
    try:
        logger.info(f"Aborting multipart upload: {request.upload_id}")

        s3_client.abort_multipart_upload(
            Bucket=BUCKET_NAME,
            Key=request.object_name,
            UploadId=request.upload_id
        )

        logger.info("Multipart upload aborted successfully")
        return {"message": "Multipart upload aborted successfully"}

    except Exception as err:
        logger.error(f"Abort multipart upload error: {err}")
        raise HTTPException(status_code=500, detail=str(err))



@app.get("/api/files")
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

@app.get("/api/download/{filename}")
async def download_file(filename: str):
    """Скачивание файла из MinIO"""
    try:
        response = minio_client.get_object(BUCKET_NAME, filename)
        file_content = response.read()
        response.close()
        response.release_conn()

        return Response(
            content=file_content,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    except S3Error as e:
        raise HTTPException(status_code=404, detail="Файл не найден")


@app.delete("/api/files/{filename}")
async def delete_file(filename: str):
    """Удаление файла из MinIO"""
    logger.info(f"AAAAAAAAAAAAAAAAAA Deleting file: {filename}")
    try:
        minio_client.remove_object(BUCKET_NAME, filename)
        return {"message": f"Файл {filename} удален"}
    except S3Error as e:
        raise HTTPException(status_code=404, detail="Файл не найден")

@app.get("/api/presigned-url/{filename}")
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