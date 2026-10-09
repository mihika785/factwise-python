"""Domain exceptions shared by the storage layer and the API implementations."""


class ApiError(Exception):
    """Base class for every error the APIs raise deliberately."""


class ValidationError(ApiError):
    """Input is malformed or violates a constraint (length, missing field, bad status...)."""


class NotFoundError(ApiError):
    """Referenced entity (user, team, board, task) does not exist."""


class DuplicateError(ApiError):
    """A uniqueness constraint (user name, team name, board name per team...) was violated."""


class StateError(ApiError):
    """Operation not allowed in the current state (e.g. adding a task to a CLOSED board)."""
