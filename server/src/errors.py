"""One error shape for every API failure:

    {"error": {"code": "rate_limited", "message": "...", "retryable": true, "request_id": "..."}}

`code` is stable and meant for the client to branch on; `message` is written
for people.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logging_setup import request_id_var

log = logging.getLogger("api.errors")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False,
                 headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable
        self.headers = headers or {}


def not_found(what: str = "Conversation") -> AppError:
    # Used for "doesn't exist" and "belongs to someone else" alike, so ids
    # can't be probed.
    return AppError(404, "not_found", f"{what} not found.")


def error_body(code: str, message: str, retryable: bool = False, **extra) -> dict:
    return {"error": {"code": code, "message": message, "retryable": retryable,
                      "request_id": request_id_var.get(), **extra}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(error_body(exc.code, exc.message, exc.retryable),
                            status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]}
                  for e in exc.errors()]
        first = fields[0]["message"] if fields else "Invalid request."
        return JSONResponse(error_body("invalid_request", first, fields=fields), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return JSONResponse(error_body(code, str(exc.detail)), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.exception("Unhandled error")
        return JSONResponse(error_body("internal_error", "Something went wrong on our side. Please try again.",
                                       retryable=True), status_code=500)
