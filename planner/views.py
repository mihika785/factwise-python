"""
Thin HTTP layer: every API method of the implementation classes is exposed as
a JSON endpoint. No business logic lives here - it only translates HTTP <->
the JSON-string interface of UserImpl / TeamImpl / ProjectBoardImpl.

* GET  endpoints take no input; POST endpoints pass the raw request body
  (a JSON string) straight to the implementation.
* Domain exceptions become JSON errors: {"error": "<message>"}.
"""
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods

from exceptions import ApiError, DuplicateError, NotFoundError, StateError, ValidationError
from implementation import ProjectBoardImpl, TeamImpl, UserImpl

# One shared instance per service (looked up per request so tests can swap them).
SERVICES = {"users": UserImpl(), "teams": TeamImpl(), "boards": ProjectBoardImpl()}

# (url path, service, method name, HTTP verb)
ROUTES = [
    ("users/create", "users", "create_user", "POST"),
    ("users/list", "users", "list_users", "GET"),
    ("users/describe", "users", "describe_user", "POST"),
    ("users/update", "users", "update_user", "POST"),
    ("users/teams", "users", "get_user_teams", "POST"),
    ("teams/create", "teams", "create_team", "POST"),
    ("teams/list", "teams", "list_teams", "GET"),
    ("teams/describe", "teams", "describe_team", "POST"),
    ("teams/update", "teams", "update_team", "POST"),
    ("teams/add_users", "teams", "add_users_to_team", "POST"),
    ("teams/remove_users", "teams", "remove_users_from_team", "POST"),
    ("teams/users", "teams", "list_team_users", "POST"),
    ("boards/create", "boards", "create_board", "POST"),
    ("boards/close", "boards", "close_board", "POST"),
    ("boards/list", "boards", "list_boards", "POST"),
    ("boards/export", "boards", "export_board", "POST"),
    ("tasks/add", "boards", "add_task", "POST"),
    ("tasks/update_status", "boards", "update_task_status", "POST"),
]

_STATUS_BY_ERROR = (
    (ValidationError, 400),
    (NotFoundError, 404),
    (DuplicateError, 409),
    (StateError, 409),
)


def _status_for(error: ApiError) -> int:
    return next((code for cls, code in _STATUS_BY_ERROR if isinstance(error, cls)), 400)


def make_view(service: str, method: str, verb: str):
    @require_http_methods([verb])
    def view(request):
        handler = getattr(SERVICES[service], method)
        try:
            payload = handler() if verb == "GET" else handler(_decode(request.body))
        except ApiError as exc:
            return JsonResponse({"error": str(exc)}, status=_status_for(exc))
        return HttpResponse(payload, content_type="application/json")

    view.__name__ = method
    return view


def _decode(body: bytes) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        raise ValidationError("Request body must be UTF-8 encoded JSON")
