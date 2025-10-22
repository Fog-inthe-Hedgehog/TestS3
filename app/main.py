from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from app.routes import upload

app = FastAPI(
    title="MinIO File Upload API",
    description="API для загрузки файлов в MinIO с использованием FastAPI",
    version="1.0.0"
)

# Подключаем роуты
app.include_router(upload.router)

@app.get("/")
async def root():
    """Корневой endpoint"""
    return {"message": "MinIO File Upload API"}

@app.get("/health")
async def health_check():
    """Проверка здоровья приложения"""
    return {"status": "healthy", "service": "minio-fastapi-app"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)