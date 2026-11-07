"""Errors raised by stage functions. Messages are shown in the UI (NFR-U2)."""


class StageError(Exception):
    """A stage failed for a known reason.

    reason: what went wrong, one sentence.
    hint: what the owner should do next.
    retryable: False when retrying cannot help (bad file, invalid URL, size limit).
    """

    def __init__(self, reason: str, hint: str, *, retryable: bool = True) -> None:
        super().__init__(reason)
        self.reason = reason
        self.hint = hint
        self.retryable = retryable


class SourceDeletedError(Exception):
    """The source was deleted while its stage was running."""
