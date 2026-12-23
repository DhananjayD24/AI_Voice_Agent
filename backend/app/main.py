from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import router
from app.core.config import settings
from app.services.context import ToolError

app = FastAPI(title=settings.app_name, debug=False, openapi_url=None)
app.include_router(router)


@app.exception_handler(ToolError)
async def unavailable(_: Request, exc: ToolError):
    status = 503 if exc.code == "CATALOG_UNAVAILABLE" else 404
    return JSONResponse(status_code=status, content={"detail": exc.message})


@app.exception_handler(Exception)
async def database_error(_: Request, exc: Exception):
    return JSONResponse(status_code=503, content={"detail": "Hotel service temporarily unavailable."})
