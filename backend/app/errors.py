from enum import Enum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ErrorCode(str, Enum):
    ALLERGEN_BLOCKED = "ALLERGEN_BLOCKED"
    DIET_BLOCKED = "DIET_BLOCKED"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    OUT_OF_CITY = "OUT_OF_CITY"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CART_CONFLICT = "CART_CONFLICT"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    HIGH_VALUE_CONFIRMATION_REQUIRED = "HIGH_VALUE_CONFIRMATION_REQUIRED"
    NOT_FOUND = "NOT_FOUND"
    CANCEL_NOT_ALLOWED = "CANCEL_NOT_ALLOWED"
    INVALID_INPUT = "INVALID_INPUT"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    RATE_LIMITED = "RATE_LIMITED"
    CONFLICT = "CONFLICT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


DEFAULT_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.ALLERGEN_BLOCKED: 422,
    ErrorCode.DIET_BLOCKED: 422,
    ErrorCode.RESTAURANT_CLOSED: 409,
    ErrorCode.OUT_OF_CITY: 422,
    ErrorCode.BUDGET_EXCEEDED: 422,
    ErrorCode.CART_CONFLICT: 409,
    ErrorCode.CONFIRMATION_INVALID: 409,
    ErrorCode.HIGH_VALUE_CONFIRMATION_REQUIRED: 409,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CANCEL_NOT_ALLOWED: 409,
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.CONFLICT: 409,
    ErrorCode.INTERNAL_ERROR: 500,
}


class AppError(Exception):
    """Domain error mapped cleanly to HTTP and MCP error payloads."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = ErrorCode(code) if not isinstance(code, ErrorCode) else code
        self.message = message
        self.status_code = status_code if status_code is not None else DEFAULT_HTTP_STATUS[self.code]
        self.details = details or {}
        self.headers = headers or {}


def _sanitize_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip raw input values and context objects so secrets (passwords/tokens) never echo."""
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        loc = [str(part) for part in err.get("loc", ())]
        msg = str(err.get("msg", "Invalid value"))
        err_type = str(err.get("type", "value_error"))
        # Drop `input` and `ctx` completely to guarantee passwords/tokens never echo.
        sanitized.append({"loc": loc, "msg": msg, "type": err_type})
    return sanitized


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code.value,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = _sanitize_validation_errors(exc.errors())
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": ErrorCode.INVALID_INPUT.value,
                    "message": "Invalid request payload",
                    "details": {"fields": fields},
                }
            },
        )
