class ServiceError(Exception):
    status_code = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail
        self.extra: dict[str, object] = {}


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409

    def __init__(self, detail: str, extra: dict[str, object] | None = None) -> None:
        super().__init__(detail)
        self.extra = extra or {}


class InvalidRequestError(ServiceError):
    status_code = 422


class PayloadTooLargeError(ServiceError):
    status_code = 413


class ImportValidationError(InvalidRequestError):
    """An imported file failed validation; `errors` are readable per-field lines (FR-HLT-08)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("The file is not a valid candidates document. Fix these and import again.")
        self.extra = {"errors": errors}
