"""Expose explicit display codes while preserving diagnostic HTTP details."""
from __future__ import annotations

from typing import Any
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from agent.UserMessages import errorDescriptor, fieldDescriptor


def installErrorHandlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def httpError(_request: Request, error: HTTPException) -> JSONResponse:
        descriptor = errorDescriptor(error)
        return JSONResponse(descriptor,
                            status_code=error.status_code, headers=error.headers)

    @app.exception_handler(Exception)
    async def unexpectedError(_request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(errorDescriptor(error), status_code=500)

    @app.exception_handler(RequestValidationError)
    async def invalidRequest(_request: Request, error: RequestValidationError) -> JSONResponse:
        # Pydantic input/ctx can contain credentials and raw exception objects.
        # Return only public validation structure, never the submitted values.
        issues: list[dict[str, Any]] = [
            {"type": item["type"], "loc": list(item["loc"])}
            for item in error.errors()
        ]
        field = fieldDescriptor(str(issues[0]["loc"][-1])) if issues and issues[0]["loc"] else ""
        descriptor = {"code":"errors.fieldValidation","params":{"field":field}} if isinstance(field,dict) else {"code":"errors.validation","params":{}}
        return JSONResponse({"detail": issues, **descriptor}, status_code=422)
