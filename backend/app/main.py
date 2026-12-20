from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
import os

from app.core.db import engine, Base
from app.api.routes import router as api_router
from app.ws.routes import router as ws_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # MVP convenience: create tables if not exist (Alembic is also provided)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Background clock ticker intentionally disabled for simplified deployment.
    # Time/flag is applied on move/get/heartbeat (see routes/game_service).
    yield


app = FastAPI(title="DuChess API", lifespan=lifespan)

# Mini App runs on different origin (telegram webview) but we also serve via nginx same domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in prod
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")
app.include_router(ws_router)


@app.get("/health")
async def health():
    return {"ok": True}


# Optional: serve built frontend from the same container (useful for Render single-service deploy)
FRONTEND_DIST = os.getenv("FRONTEND_DIST", "/app/frontend/dist")
if os.path.isdir(FRONTEND_DIST):
    assets_dir = os.path.join(FRONTEND_DIST, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        # Do not shadow API/WS/health
        if full_path.startswith("api/") or full_path.startswith("ws/") or full_path == "health":
            raise HTTPException(status_code=404, detail="Not found")
        file_path = os.path.join(FRONTEND_DIST, full_path)
        if full_path and os.path.isfile(file_path):
            return FileResponse(file_path)
        index_path = os.path.join(FRONTEND_DIST, "index.html")
        if os.path.isfile(index_path):
            return FileResponse(index_path)
        raise HTTPException(status_code=404, detail="Frontend build not found")
