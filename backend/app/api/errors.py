from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.services.errors import ConflictError, ServiceError


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def _service_error(_request: Request, exc: ServiceError) -> JSONResponse:
        body: dict[str, object] = {"detail": exc.detail}
        if isinstance(exc, ConflictError):
            body.update(exc.extra)
        return JSONResponse(status_code=exc.status_code, content=body)
