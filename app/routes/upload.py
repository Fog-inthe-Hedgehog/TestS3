import os
import uuid
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from fastapi.responses import HTMLResponse, JSONResponse
from minio import Minio
from minio.error import S3Error
import aiofiles

from app.dependencies import get_minio_client

router = APIRouter()

@router.get("/", response_class=HTMLResponse)
async def upload_form():
    """Отображение формы загрузки файла"""
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Загрузка файлов в MinIO</title>
        <style>
            body { font-family: Arial, sans-serif; margin: 40px; }
            .container { max-width: 500px; margin: 0 auto; }
            .form-group { margin-bottom: 20px; }
            input[type="file"] { width: 100%; padding: 10px; }
            button { background-color: #007bff; color: white; padding: 10px 20px; border: none; cursor: pointer; }
            button:hover { background-color: #0056b3; }
            .message { margin-top: 20px; padding: 10px; border-radius: 5px; }
            .success { background-color: #d4edda; color: #155724; }
            .error { background-color: #f8d7da; color: #721c24; }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>Загрузка файла в MinIO</h1>
            <form action="/upload/" method="post" enctype="multipart/form-data" id="uploadForm">
                <div class="form-group">
                    <input type="file" name="file" required>
                </div>
                <button type="submit">Загрузить файл</button>
            </form>
            <div id="message"></div>
        </div>
        <script>
            document.getElementById('uploadForm').addEventListener('submit', async function(e) {
                e.preventDefault();
                const formData = new FormData(this);
                const messageDiv = document.getElementById('message');

                try {
                    const response = await fetch('/upload/', {
                        method: 'POST',
                        body: formData
                    });

                    const result = await response.json();

                    if (response.ok) {
                        messageDiv.innerHTML = `<div class="message success">Файл успешно загружен!<br>Object: ${result.object_name}<br>Размер: ${result.file_size} байт</div>`;
                    } else {
                        messageDiv.innerHTML = `<div class="message error">Ошибка: ${result.detail}</div>`;
                    }
                } catch (error) {
                    messageDiv.innerHTML = `<div class="message error">Ошибка сети: ${error.message}</div>`;
                }
            });
        </script>
    </body>
    </html>
    """

@router.post("/upload/")
async def upload_file(
    file: UploadFile = File(...),
    minio_client: Minio = Depends(get_minio_client)
):
    """Загрузка файла в MinIO"""
    try:
        # Проверяем существование бакета
        bucket_name = "uploads"
        if not minio_client.bucket_exists(bucket_name):
            minio_client.make_bucket(bucket_name)

        # Генерируем уникальное имя файла
        file_extension = os.path.splitext(file.filename)[1]
        object_name = f"{uuid.uuid4()}{file_extension}"

        # Сохраняем файл временно
        temp_path = f"/app/temp_uploads/{object_name}"
        async with aiofiles.open(temp_path, 'wb') as out_file:
            content = await file.read()
            await out_file.write(content)

        # Загружаем в MinIO
        minio_client.fput_object(
            bucket_name=bucket_name,
            object_name=object_name,
            file_path=temp_path,
            content_type=file.content_type,
            metadata={
                "original-filename": file.filename,
                "content-type": file.content_type or "application/octet-stream"
            }
        )

        # Удаляем временный файл
        os.unlink(temp_path)

        return JSONResponse(
            content={
                "message": "Файл успешно загружен",
                "object_name": object_name,
                "original_filename": file.filename,
                "file_size": len(content),
                "content_type": file.content_type
            },
            status_code=200
        )

    except S3Error as e:
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка MinIO: {e.message}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка загрузки файла: {str(e)}"
        )

@router.get("/files/")
async def list_files(
    minio_client: Minio = Depends(get_minio_client)
):
    """Получение списка файлов в бакете"""
    try:
        bucket_name = "uploads"
        if not minio_client.bucket_exists(bucket_name):
            return {"files": []}

        objects = minio_client.list_objects(bucket_name)
        files = []

        for obj in objects:
            files.append({
                "object_name": obj.object_name,
                "size": obj.size,
                "last_modified": obj.last_modified.isoformat() if obj.last_modified else None
            })

        return {"files": files}

    except S3Error as e:
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка MinIO: {e.message}"
        )