"""Domain errors mapped to the {"error", "message"} response shape."""

from __future__ import annotations


class AppError(Exception):
    status_code = 400
    code = "validation_error"

    def __init__(self, message: str, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


class ValidationError(AppError):
    status_code = 400
    code = "validation_error"


class UnknownTicker(AppError):
    status_code = 404
    code = "unknown_ticker"


class InsufficientCash(AppError):
    status_code = 400
    code = "insufficient_cash"


class InsufficientShares(AppError):
    status_code = 400
    code = "insufficient_shares"
