from fastapi import APIRouter

from app.api.v1 import admin, analytics, auth, documents, health, ingestion, rag

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(health.router)
v1_router.include_router(auth.router)
v1_router.include_router(admin.router)
v1_router.include_router(documents.router)
v1_router.include_router(analytics.router)
v1_router.include_router(rag.router)
v1_router.include_router(ingestion.router)
