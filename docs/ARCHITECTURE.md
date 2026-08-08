# Architecture notes

## Request lifecycle

```
1. Client sends   POST /api/v1/employees
2. CORSMiddleware
3. RequestContextMiddleware   → assigns X-Request-ID, starts the timer
4. FastAPI routing            → matches app/api/v1/endpoints/employees.py
5. Dependency resolution      → get_db → repository → service
6. Pydantic validation        → EmployeeCreate; failure short-circuits to 422
7. Route handler              → service.create(payload)
8. Service                    → uniqueness checks, logging
9. Repository                 → session.add / commit / refresh
10. Response serialisation    → response_model=EmployeeRead filters the output
11. Middleware                → adds X-Request-ID + X-Process-Time-ms, logs the access line
```

Any exception raised in steps 5–10 is caught by the handlers registered in
`app/core/handlers.py` and converted to the single error envelope.

## Why exceptions, not return codes

The service raises `EmployeeNotFoundError`. It does not return `None`, and it does not
raise `HTTPException`. Two consequences:

* The service is reusable outside HTTP — a CLI command, a Celery task or a gRPC handler
  can call it unchanged.
* Routers contain no error-handling branches, so the happy path is the only path you read.

## Trade-offs taken deliberately

| Choice | Trade-off | When to revisit |
|---|---|---|
| Sync SQLAlchemy | Simpler to read and debug; blocks a worker thread per query | High concurrency + slow queries → move to async SQLAlchemy |
| `create_all()` on startup | Zero setup for a demo | Any real deployment → Alembic migrations |
| SQLite default | Runs anywhere, no service to start | Production → Postgres (already stubbed in compose) |
| Offset pagination | Simple, gives exact page counts | Very large tables → keyset/cursor pagination |
| No auth | Keeps the focus on the API patterns | Add a `get_current_user` dependency; the DI chain is already in place |

## Adding a new resource

1. `app/models/<resource>.py` — ORM model
2. `app/schemas/<resource>.py` — Create / Update / Read
3. `app/repositories/<resource>_repository.py` — queries
4. `app/services/<resource>_service.py` — rules
5. `app/api/v1/endpoints/<resource>.py` — routes
6. Register in `app/api/v1/router.py`

Nothing existing changes.
