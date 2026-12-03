"""领域错误与统一错误模型。

统一错误信封 {error: {code, message, hint}} 是可集成性的基础：
前端、脚本、第三方消费者用同一套解析逻辑处理失败。
"""

from __future__ import annotations


class AppError(Exception):
    code = "internal_error"
    status_code = 500

    def __init__(self, message: str, *, hint: str = "", details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details = details or {}

    def to_dict(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.hint:
            body["hint"] = self.hint
        if self.details:
            body["details"] = self.details
        return {"error": body}


class ValidationError(AppError):
    code = "validation_error"
    status_code = 422


class NotFoundError(AppError):
    code = "not_found"
    status_code = 404


class ConflictError(AppError):
    code = "conflict"
    status_code = 409


class RateLimitError(AppError):
    code = "rate_limited"
    status_code = 429


class UnauthorizedError(AppError):
    code = "unauthorized"
    status_code = 401


class UnsafeMediaError(AppError):
    code = "unsafe_media"
    status_code = 422


class ServiceUnavailableError(AppError):
    code = "service_unavailable"
    status_code = 503
