# Team Project Planner

A Django-based team project planner for managing users, teams, project boards, and tasks. Data is persisted locally using JSON files.

## Run the Project

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Check the Django configuration:

```bash
python manage.py check
```

Run the Django server:

```bash
python manage.py runserver
```

The server will be available at `http://127.0.0.1:8000/`.

## Run Tests

Run the business-logic tests:

```bash
python -m unittest test_implementation -v
```

Run the Django API tests:

```bash
python manage.py test planner -v 2
```

## Architecture

- `user_base.py`, `team_base.py`, `project_board_base.py`: Provided abstract interfaces.
- `implementation.py`: Concrete implementations and business rules for users, teams, boards, and tasks.
- `storage.py`: Local JSON persistence, unique indexes, and atomic file writes.
- `exceptions.py`: Custom exceptions for validation errors, missing records, duplicates, and invalid states.
- `manage.py`: Django command-line entry point.
- `planner/`: Django configuration, URL routing, HTTP views, and API tests.
- `db/`: JSON files used to persist application data.
- `out/`: Exported project-board text files.

## API Endpoints

All request bodies use JSON where required.

### Users

- `POST /users/create`
- `GET /users/list`
- `POST /users/describe`
- `POST /users/update`
- `POST /users/teams`

### Teams

- `POST /teams/create`
- `GET /teams/list`
- `POST /teams/describe`
- `POST /teams/update`
- `POST /teams/add_users`
- `POST /teams/remove_users`
- `POST /teams/users`

### Boards and Tasks

- `POST /boards/create`
- `POST /boards/close`
- `POST /boards/list`
- `POST /boards/export`
- `POST /tasks/add`
- `POST /tasks/update_status`

Invalid requests return JSON error responses with appropriate HTTP status codes.

## Design Decisions

- **Modular architecture:** Business rules are separated from Django HTTP handling and storage.
- **Local persistence:** JSON files store records between application restarts.
- **Validation:** Input constraints and entity relationships are checked before changes are saved.
- **Uniqueness:** User names, team names, board names within a team, and task titles within a board must be unique.
- **Error handling:** Custom exceptions are translated into HTTP error responses.
- **Board export:** Boards can be exported as readable text files showing tasks, statuses, assignees, and progress.

## Assumptions

- User descriptions are represented by their display names because the user model has no separate description field.
- Tasks belong to a board, and task assignees must be members of the board's team.
- Team administrators are members of their teams and cannot be removed.
- A team can have at most 50 members.
- A board can be closed only when all its tasks are complete.
- Closed boards cannot be modified.
- Optional creation timestamps default to the current UTC time.

## Limitations and Future Improvements

- JSON files are suitable for a small local application; a database could support larger workloads.
- Authentication, authorization, pagination, and task movement between boards could be added in future versions.