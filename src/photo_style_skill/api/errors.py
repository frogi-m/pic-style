from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError
from photo_style_skill.domain.results import PublicError

_STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.AUTHENTICATION_FAILED: 401,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INVALID_REQUEST: 422,
    ErrorCode.INVALID_IMAGE: 422,
    ErrorCode.UNSUPPORTED_IMAGE_FORMAT: 415,
    ErrorCode.IMAGE_TOO_LARGE: 413,
    ErrorCode.IMAGE_TOO_SMALL: 422,
    ErrorCode.ASSET_NOT_FOUND: 404,
    ErrorCode.ASSET_FETCH_DENIED: 403,
    ErrorCode.UNSAFE_INPUT: 422,
    ErrorCode.UNSAFE_OUTPUT: 422,
    ErrorCode.PROVIDER_UNAVAILABLE: 503,
    ErrorCode.MODEL_NOT_READY: 503,
    ErrorCode.GENERATION_FAILED: 500,
    ErrorCode.GENERATION_OUT_OF_MEMORY: 503,
    ErrorCode.GENERATION_TIMED_OUT: 504,
    ErrorCode.QUALITY_GATE_FAILED: 422,
    ErrorCode.STORAGE_FAILED: 503,
    ErrorCode.CANCELLED: 409,
    ErrorCode.INTERNAL_ERROR: 500,
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(SkillError)
    async def skill_error_handler(_request: Request, exc: SkillError) -> JSONResponse:
        payload = PublicError(
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
            diagnostic_id=exc.diagnostic_id,
        )
        return JSONResponse(
            status_code=_STATUS_BY_CODE[exc.code],
            content={"error": payload.model_dump(mode="json")},
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        payload = PublicError(
            code=ErrorCode.INVALID_REQUEST,
            message="The request did not match the Skill schema.",
            retryable=False,
            diagnostic_id=uuid.uuid4().hex,
        )
        return JSONResponse(status_code=422, content={"error": payload.model_dump(mode="json")})
