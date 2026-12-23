import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import router
from app.core.config import settings
from app.services import catalog
from app.services.context import ToolError


@asynccontextmanager
async def lifespan(_: FastAPI):
    # A fresh Render instance has no locally published catalog or bind mount.
    if os.getenv("RENDER") == "true" and not catalog.PATH.exists():
        from scripts.refresh_catalog import fetch, publish

        try:
            publish(await fetch(), catalog.PATH)
        except Exception as exc:
            raise RuntimeError(
                f"Render catalog initialization failed ({type(exc).__name__}). "
                "Check DATABASE_URL, populated hotel tables and catalog permissions."
            ) from None
        logging.getLogger("uvicorn.error").info("Render hotel catalog initialized")
    yield


app = FastAPI(title=settings.app_name, debug=False, openapi_url=None, lifespan=lifespan)
app.include_router(router)


@app.exception_handler(ToolError)
async def unavailable(_: Request, exc: ToolError):
    status = 503 if exc.code == "CATALOG_UNAVAILABLE" else 404
    return JSONResponse(status_code=status, content={"detail": exc.message})


@app.exception_handler(Exception)
async def database_error(_: Request, exc: Exception):
    return JSONResponse(status_code=503, content={"detail": "Hotel service temporarily unavailable."})
