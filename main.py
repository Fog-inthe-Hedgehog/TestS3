from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse
from minio import Minio
from minio.error import S3Error
import uuid
import io
from config import settings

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
    with open("templates.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())
    
@app.get("/")
async def root():
    return {"message": "MinIO FastAPI Example"}

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """Загрузка файла в MinIO"""
    try:
        # Генерируем уникальное имя файла
        file_extension = file.filename.split('.')[-1] if '.' in file.filename else ''
        unique_filename = f"{uuid.uuid4()}.{file_extension}" if file_extension else str(uuid.uuid4())

        # Читаем содержимое файла
        file_content = await file.read()

        # Загружаем в MinIO
        minio_client.put_object(
            bucket_name=BUCKET_NAME,
            object_name=unique_filename,
            data=io.BytesIO(file_content),
            length=len(file_content),
            content_type=file.content_type
        )

        return {
            "filename": unique_filename,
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
        # Получаем объект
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