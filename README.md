# Employee Management REST API

A production-style REST API built with **FastAPI**, demonstrating layered architecture,
**JWT authentication with role-based access**, dependency injection, Pydantic
validation, auto-generated Swagger docs, structured logging and containerisation.

**59 tests passing** · [Authentication deep-dive](docs/AUTHENTICATION.md) · [Kubernetes deployment](docs/KUBERNETES.md) · [Architecture](docs/ARCHITECTURE.md) · [Roadmap](docs/ROADMAP.md)

---

## Quick start

### Local

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Open **http://localhost:8000/docs**. On first start the app seeds 25 demo employees
and a bootstrap admin: **`admin@example.com` / `Admin@12345`**.

Click **Authorize** in Swagger, log in with those credentials, and every "Try it out"
call below carries your token. (Change that password immediately outside of local dev —
and set a real `SECRET_KEY`; the app refuses to start in production without one.)

### Docker

```bash
docker compose up --build          # or: docker build -t employee-api . && docker run -p 8000:8000 employee-api
```

### Kubernetes (Minikube or Docker Desktop)

```bash
eval $(minikube docker-env)                          # Minikube only - shares Docker Desktop's daemon already
docker build -t employee-management-api:1.0.0 .
kubectl apply -k k8s/
kubectl rollout status deployment/employee-api -n employee-api
kubectl port-forward -n employee-api svc/employee-api 8000:80   # or use the Ingress - see docs/KUBERNETES.md
```

Full write-up — every manifest explained, plus live scaling / rolling-update /
rollback demos — in **[docs/KUBERNETES.md](docs/KUBERNETES.md)**.

### Tests

```bash
pytest -v      # 59 tests: CRUD, validation, search, filter, sort, pagination,
               # error envelopes, JWT lifecycle, roles, refresh rotation & reuse detection
```

---

## 1. API design

The API is **resource-oriented**: one noun (`employees`), HTTP verbs for the actions,
and status codes that carry meaning.

| Decision | Choice | Why |
|---|---|---|
| Versioning | URL prefix `/api/v1` | Explicit, cache-friendly, easy to run v1 and v2 side by side |
| Collection vs item | `/employees` and `/employees/{id}` | Standard REST shape; no verbs in URLs |
| Search / filter / sort / paginate | **Query parameters on the collection**, not new endpoints | They compose — one endpoint answers thousands of questions |
| Partial vs full update | `PATCH` and `PUT` are both supported | `PUT` replaces, `PATCH` merges — this is what the verbs actually mean |
| Delete | `204 No Content` | Nothing meaningful to return |
| Errors | One envelope, always | Clients write one error handler, not twenty |

### Layered architecture

```
HTTP request
     │
     ▼
┌─────────────┐  parses & validates input, returns response_model
│   Router    │  app/api/v1/endpoints/employees.py
└─────┬───────┘
      │ depends on
      ▼
┌─────────────┐  business rules: uniqueness, sort whitelist, logging
│   Service   │  app/services/employee_service.py
└─────┬───────┘  raises domain exceptions (never HTTP)
      │ depends on
      ▼
┌─────────────┐  the only module that knows SQLAlchemy exists
│ Repository  │  app/repositories/employee_repository.py
└─────┬───────┘
      ▼
   Database
```

The payoff: the router has no `try/except` and no SQL. The service has no HTTP.
The repository has no business rules. Each layer is independently testable, and
swapping SQLite for Postgres touches exactly one file.

### The error envelope

Every failure — validation, not-found, conflict, database, unhandled crash —
comes back in the same shape:

```json
{
  "success": false,
  "error": {
    "code": "employee_not_found",
    "message": "Employee with id '9999' was not found.",
    "details": null
  },
  "request_id": "772335a9-10ea-4cb8-b259-ba959a7d1a2d",
  "path": "/api/v1/employees/9999"
}
```

`request_id` also comes back as an `X-Request-ID` header and appears in every log
line for that request — so a user can report an id and you can find the exact trace.

---

## 2. Authentication & authorisation

Full write-up in **[docs/AUTHENTICATION.md](docs/AUTHENTICATION.md)**. The short version:

| Piece | Choice |
|---|---|
| Scheme | OAuth2 **password flow**, JWT bearer tokens |
| Hashing | **bcrypt**, cost 12, per-password salt, transparent rehash on policy change |
| Access token | 15 minutes, stateless, carries `sub` / `role` / `type` |
| Refresh token | 7 days, **rotating**, stored as a SHA-256 digest, **reuse ⇒ revoke all sessions** |
| Roles | `admin` (full access) and `user` (read-only on employees) |
| Enforcement | A `RoleChecker` callable dependency — never `if` statements in handlers |

```
POST /auth/register  →  bcrypt hash stored, role = "user"
POST /auth/login     →  access_token (15 min) + refresh_token (7 days)
     Authorization: Bearer <access_token>  →  get_current_user  →  RoleChecker
POST /auth/refresh   →  old token burned, new pair issued
                        replay a burned token ⇒ every session revoked
```

**Access matrix**

| Role | Read employees | Write employees | `/users` admin routes |
|---|---|---|---|
| `user` | ✅ | ❌ 403 | ❌ 403 |
| `admin` | ✅ | ✅ | ✅ |

**The details that matter**, each with a test asserting it:

* An unknown email and a wrong password return **byte-identical** responses, and take
  the same time (`fake_verify()` burns matching CPU) — no account enumeration.
* Every token carries a `type` claim, so a refresh token cannot be replayed as an
  access token — without it, a 15-minute session is secretly a 7-day one.
* Refresh tokens rotate on every use; a replayed token is treated as a breach and
  revokes the user's whole token family (OAuth 2.0 BCP's recommended strategy).
* Role changes, deactivation and password changes all revoke existing sessions —
  otherwise a demoted admin keeps admin rights until their access token expires.
* `401` (who are you?) and `403` (I know, and no) are kept distinct, so clients know
  whether refreshing will help.
* The app **refuses to boot** in production with the default `SECRET_KEY` or with
  `CORS_ORIGINS="*"`.
* Passwords over 72 bytes are rejected rather than silently truncated by bcrypt.

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -d "username=admin@example.com&password=Admin@12345" | jq -r .access_token)

curl http://localhost:8000/api/v1/employees -H "Authorization: Bearer $TOKEN"
```

---

## 3. Routes

| Method | Path | Description | Success | Errors |
|---|---|---|---|---|
| `POST` | `/api/v1/employees` | Create an employee **(admin)** | `201` | `401`, `403`, `409`, `422` |
| `GET` | `/api/v1/employees` | List — search + filter + sort + paginate | `200` | `400` bad sort field |
| `GET` | `/api/v1/employees/search` | Search alias (same params) | `200` | `400` |
| `GET` | `/api/v1/employees/stats` | Head-count & average salary per department | `200` | — |
| `GET` | `/api/v1/employees/{id}` | Fetch one | `200` | `404` |
| `PUT` | `/api/v1/employees/{id}` | Full replace **(admin)** | `200` | `401`, `403`, `404`, `409` |
| `PATCH` | `/api/v1/employees/{id}` | Partial update **(admin)** | `200` | `401`, `403`, `404`, `409` |
| `DELETE` | `/api/v1/employees/{id}` | Delete **(admin)** | `204` | `401`, `403`, `404` |
| `POST` | `/api/v1/auth/register` | Sign up (role `user`) | `201` | `409`, `422` |
| `POST` | `/api/v1/auth/login` | OAuth2 password flow | `200` | `401` |
| `POST` | `/api/v1/auth/refresh` | Rotate the token pair | `200` | `401` |
| `POST` | `/api/v1/auth/logout` | Revoke this session | `200` | — |
| `POST` | `/api/v1/auth/logout-all` | Revoke every session | `200` | `401` |
| `GET` | `/api/v1/auth/me` | Current account | `200` | `401` |
| `POST` | `/api/v1/auth/change-password` | Change password, revoke sessions | `200` | `401` |
| `GET`/`POST` | `/api/v1/users` | List / create accounts **(admin)** | `200`/`201` | `401`, `403` |
| `PATCH` | `/api/v1/users/{id}/role` | Promote / demote **(admin)** | `200` | `401`, `403`, `404` |
| `PATCH` | `/api/v1/users/{id}/status` | Activate / deactivate **(admin)** | `200` | `401`, `403`, `404` |
| `GET` | `/api/v1/health` | Liveness probe | `200` | — |
| `GET` | `/api/v1/health/ready` | Readiness probe (pings the DB) | `200` | — |

> **Route order matters.** `/employees/search` and `/employees/stats` are declared
> *before* `/employees/{employee_id}`. FastAPI matches top-down, so if `{employee_id}`
> came first it would swallow `/search` and try to parse `"search"` as an int.

### Query parameters on the list endpoint

| Group | Parameters |
|---|---|
| **Search** | `q` — partial, case-insensitive, across name / email / designation / code |
| **Filter** | `department`, `status`, `designation`, `min_salary`, `max_salary`, `joined_after`, `joined_before` |
| **Sort** | `sort_by` (whitelisted), `sort_order` (`asc` \| `desc`) |
| **Paginate** | `page` (≥1), `size` (1–100) |

They combine with AND:

```
GET /api/v1/employees?q=engineer&department=Engineering&min_salary=900000&sort_by=salary&sort_order=desc&page=1&size=3
```

```json
{
  "items": [ { "id": 21, "full_name": "Karan Malhotra", "salary": 1400000, "...": "..." } ],
  "meta": { "page": 1, "size": 3, "total": 4, "total_pages": 2, "has_next": true, "has_prev": false }
}
```

Pagination returns a `meta` block rather than a bare list, so the client can render
"Page 1 of 2" without a second request.

**`sort_by` is whitelisted, not passed through.** `SORTABLE_FIELDS` in the repository
maps allowed names to ORM columns; anything else raises `InvalidSortFieldError` → `400`
with the allowed list in `details`. Interpolating a user string into `ORDER BY` is an
injection hole — this closes it.

---

## 4. Request validation

Validation happens in **three tiers**, each catching what the tier below cannot.

**Tier 1 — types and constraints (Pydantic).** Declared once, enforced everywhere,
and published to Swagger automatically:

```python
Salary = Annotated[float, Field(gt=0, le=100_000_000)]

class EmployeeBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    full_name: FullName            # 2–120 chars
    email: EmailStr                # RFC-compliant, lower-cased
    department: Department         # Enum → Swagger renders a dropdown
    salary: Salary                 # must be > 0
    date_of_joining: date
```

**Tier 2 — field validators (business rules on a single field).**

```python
@field_validator("date_of_joining")
@classmethod
def validate_joining_date(cls, value: date) -> date:
    if value > date.today():
        raise ValueError("date_of_joining cannot be in the future")
    return value
```

Also: `employee_code` must match `EMP-\d{4,6}`, `full_name` may not contain digits
(and is title-cased), `phone` must be 7–15 digits, `email` is normalised to lowercase.

**Tier 3 — model validators (rules spanning fields).** `EmployeeUpdate` rejects an
empty `PATCH` body:

```python
@model_validator(mode="after")
def at_least_one_field(self) -> "EmployeeUpdate":
    if not self.model_dump(exclude_unset=True):
        raise ValueError("provide at least one field to update")
    return self
```

**Three schemas for one resource** — because the shapes genuinely differ:

| Schema | Used for | Shape |
|---|---|---|
| `EmployeeCreate` | `POST` | all fields required, includes `employee_code` |
| `EmployeeReplace` | `PUT` | all fields required, `employee_code` immutable |
| `EmployeeUpdate` | `PATCH` | every field optional, ≥1 required |
| `EmployeeRead` | responses | adds `id`, timestamps; `from_attributes=True` reads straight off the ORM row |

A single `Employee` schema would force you to mark everything optional, and then the
API would happily accept a create request with no name.

A validation failure returns `422` with a flat, client-friendly list:

```json
{
  "success": false,
  "error": {
    "code": "validation_error",
    "message": "One or more fields failed validation.",
    "details": [
      { "field": "email",  "message": "value is not a valid email address", "type": "value_error" },
      { "field": "salary", "message": "Input should be greater than 0", "type": "greater_than" }
    ]
  },
  "request_id": "c403d960-..."
}
```

> Note `exclude_unset=True` in `PATCH`. Without it, "field not sent" and
> "field explicitly set to null" look identical, and a partial update silently
> wipes columns the client never mentioned.

---

## 5. Swagger documentation

The docs are **generated from the code**, so they cannot drift out of date.
FastAPI reads the type hints, the Pydantic models and the decorator metadata,
and produces an OpenAPI 3.1 schema.

| URL | What it is |
|---|---|
| `/docs` | Swagger UI — interactive, "Try it out" works |
| `/redoc` | ReDoc — cleaner for reading |
| `/openapi.json` | Raw schema — feed it to Postman, or generate a client SDK |

What makes the generated docs actually good rather than merely present:

1. **`response_model=`** on every route → the response schema is documented and the
   output is filtered to those fields (an accidental extra column never leaks).
2. **`responses={404: {"model": ErrorResponse}}`** → error shapes are documented too,
   not just the happy path.
3. **`summary=` and `description=`** (Markdown supported) → the collapsed route list
   is readable at a glance.
4. **`tags=`** plus `openapi_tags` metadata → routes grouped under headed sections.
5. **`examples=[...]`** on fields and `json_schema_extra` on `EmployeeCreate` →
   "Try it out" opens with a working payload already filled in.
6. **Enums** (`Department`, `EmploymentStatus`) → render as dropdowns instead of
   free-text boxes, so nobody guesses at valid values.
7. **`Query(..., description=...)`** on the DI dataclasses → every filter is documented
   with its bounds.
8. **`OAuth2PasswordBearer(tokenUrl=...)`** → Swagger renders an **Authorize** button.
   Log in once and every "Try it out" call carries the bearer token. It also publishes
   the security scheme into `components.securitySchemes`, so generated clients handle
   auth automatically.

```python
@router.post(
    "",
    response_model=EmployeeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an employee",
    responses={409: {"model": ErrorResponse, "description": "Duplicate code or email"}},
)
def create_employee(payload: EmployeeCreate, service: EmployeeServiceDep) -> EmployeeRead:
    return service.create(payload)
```

That one decorator produces the route entry, the request schema, the `201` response
schema, the `409` schema and the `422` schema — all of it.

---

## 6. Folder structure

```
employee-management-api/
├── app/
│   ├── main.py                     # app factory: middleware, docs, lifespan, routers
│   │
│   ├── core/                       # cross-cutting concerns
│   │   ├── config.py               # pydantic-settings, env-driven + prod secret guard
│   │   ├── security.py             # bcrypt hashing, JWT encode/decode (pure functions)
│   │   ├── logging_config.py       # JSON formatter + request-id ContextVar
│   │   ├── exceptions.py           # domain exception hierarchy
│   │   └── handlers.py             # exception → HTTP envelope translation
│   │
│   ├── db/
│   │   ├── database.py             # engine, SessionLocal, Base
│   │   └── seed.py                 # 25 demo employees
│   │
│   ├── models/
│   │   ├── employee.py             # SQLAlchemy ORM + Department/Status enums
│   │   └── user.py                 # User + RefreshToken (revocation list) + Role enum
│   │
│   ├── schemas/                    # the API contract (Pydantic)
│   │   ├── common.py               # Page[T], PageMeta, ErrorResponse
│   │   ├── employee.py             # Create / Replace / Update / Read
│   │   └── auth.py                 # UserCreate, TokenPair, PasswordChange, ...
│   │
│   ├── repositories/               # data access — the only SQLAlchemy consumer
│   │   ├── employee_repository.py
│   │   └── user_repository.py
│   │
│   ├── services/                   # business rules
│   │   ├── employee_service.py
│   │   └── auth_service.py         # login, rotation, reuse detection, roles
│   │
│   ├── api/
│   │   ├── deps.py                 # DI: get_db, services, query params,
│   │   │                           #     get_current_user, RoleChecker
│   │   └── v1/
│   │       ├── router.py           # aggregates the v1 routers
│   │       └── endpoints/
│   │           ├── employees.py
│   │           ├── auth.py
│   │           ├── users.py        # admin-only, gated at the router level
│   │           └── health.py
│   │
│   └── middleware/request_context.py   # correlation id, access log, timing
│
├── tests/                          # 59 tests, DB swapped via dependency_overrides
│   ├── test_employees.py
│   └── test_auth.py
├── Dockerfile                      # multi-stage, non-root, healthcheck
├── docker-compose.yml
├── k8s/                             # Kubernetes manifests, apply order in filenames
│   ├── 00-namespace.yaml
│   ├── 01-configmap.yaml
│   ├── 02-secret.yaml               # template - fake password, real one via kubectl create secret
│   ├── 03-pvc.yaml
│   ├── 04-service.yaml
│   ├── 05-deployment.yaml           # probes, rolling-update strategy, security context
│   ├── 06-ingress.yaml
│   ├── 07-hpa.yaml                  # bonus: autoscaling
│   ├── kustomization.yaml           # `kubectl apply -k k8s/`
│   └── deploy.sh                    # narrated one-shot deploy script
├── requirements.txt / requirements-dev.txt
├── .env.example
└── Makefile
```

**Why this shape:** files are grouped by *responsibility*, not by resource. Adding a
`Department` resource means one new file in each of `models/`, `schemas/`,
`repositories/`, `services/` and `endpoints/` — and nothing existing has to change.
The alternative (`employee.py` holding model + schema + routes + queries) is faster
for one resource and unmaintainable by the fifth.

---

## 7. Dependency injection

DI is what keeps the layers from wiring themselves together by hand:

```python
request → get_db → get_employee_repository → get_employee_service → route
```

```python
DbSession = Annotated[Session, Depends(get_db)]

def get_employee_repository(session: DbSession) -> EmployeeRepository:
    return EmployeeRepository(session)

def get_employee_service(
    repository: Annotated[EmployeeRepository, Depends(get_employee_repository)],
) -> EmployeeService:
    return EmployeeService(repository)

EmployeeServiceDep = Annotated[EmployeeService, Depends(get_employee_service)]
```

The route just asks for what it needs:

```python
def get_employee(service: EmployeeServiceDep, employee_id: int = EmployeeId): ...
```

Three things fall out of this for free:

* **Session lifecycle** — `get_db` yields, then closes in `finally` and rolls back on error. No leaked connections.
* **Testing** — one line swaps the whole database: `app.dependency_overrides[get_db] = override_get_db`.
* **Reusable query params** — `PaginationParams`, `SortParams` and `EmployeeFilterParams` are dataclasses injected with `Depends()`. Declared once, reused on every list endpoint, and documented in Swagger automatically.

---

## 8. Logging

* **JSON lines** (`LOG_JSON=true`) — ready for Docker logs, ELK, Loki or CloudWatch.
* **Correlation id** — a `ContextVar` set by the middleware, injected into every record by a logging filter, returned as `X-Request-ID`, and included in error bodies.
* **Access log with timing** — method, path, status, duration, client, on every request.
* **Structured extras** — `extra={"ctx_employee_id": 42}` becomes a real JSON field, so logs are queryable instead of grep-able.

```json
{"timestamp":"2026-08-08T04:49:02+0000","level":"INFO","logger":"app.access",
 "request_id":"a4a0408d-4481-4ed3-bb9e-9639720eedb2",
 "message":"GET /api/v1/employees -> 200 (15.75ms)",
 "method":"GET","path":"/api/v1/employees","status":200,"duration_ms":15.75}
```

---

## 9. Docker

The Dockerfile is **multi-stage**: stage one builds wheels, stage two installs only
those wheels — so no compiler or build cache ships in the final image.

* Non-root `appuser` (uid 1000)
* `HEALTHCHECK` hitting `/api/v1/health`
* `PYTHONUNBUFFERED=1` so logs stream instead of buffering
* Only `app/` is copied — tests, docs and the local `.db` are excluded via `.dockerignore`
* `docker-compose.yml` mounts a named volume for the SQLite file, with a commented-out
  Postgres service ready to switch on

---

## 10. Kubernetes

Full write-up in **[docs/KUBERNETES.md](docs/KUBERNETES.md)** — every manifest
explained, plus live scaling / rolling-update / rollback demos. The short version:

| Object | File | Purpose |
|---|---|---|
| `Namespace` | `k8s/00-namespace.yaml` | Isolation boundary — one command deletes the whole app |
| `ConfigMap` | `k8s/01-configmap.yaml` | Non-secret env vars — keys match `Settings` fields in `app/core/config.py` exactly |
| `Secret` | `k8s/02-secret.yaml` | `SECRET_KEY` and the bootstrap admin password — base64-encoded, **not encrypted** |
| `PersistentVolumeClaim` | `k8s/03-pvc.yaml` | Keeps the SQLite file alive across pod restarts |
| `Deployment` | `k8s/05-deployment.yaml` | 2 replicas, rolling-update strategy, 3 probes, non-root security context, resource limits |
| `Service` | `k8s/04-service.yaml` | Stable ClusterIP + DNS name load-balancing across pods |
| `Ingress` | `k8s/06-ingress.yaml` | External HTTP entry point via an nginx controller |
| `HorizontalPodAutoscaler` | `k8s/07-hpa.yaml` | *(bonus)* auto-scales 2→5 pods on CPU |

```bash
kubectl scale deployment/employee-api -n employee-api --replicas=4               # scaling
kubectl set image deployment/employee-api employee-api=...:1.1.0 -n employee-api  # rolling update
kubectl rollout undo deployment/employee-api -n employee-api                     # rollback
```

**One caveat stated plainly rather than glossed over**: the PVC is
`ReadWriteOnce` and the database is SQLite — a single file with OS-level
locking, not a network database. Scaling replicas here demonstrates
Kubernetes orchestration mechanics safely (load-balanced reads, zero-downtime
rollouts); it does not make concurrent writes from multiple replicas safe at
real scale. That fix is Postgres (already stubbed in `docker-compose.yml`),
not a Kubernetes setting.

---

## Curl cheat-sheet

```bash
BASE=http://localhost:8000/api/v1

# Log in (OAuth2 password flow: form-encoded, field is called `username`)
TOKEN=$(curl -s -X POST $BASE/auth/login \
  -d "username=admin@example.com&password=Admin@12345" | jq -r .access_token)
AUTH="Authorization: Bearer $TOKEN"

# Create (admin)
curl -X POST $BASE/employees -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"employee_code":"EMP-9001","full_name":"Aarav Sharma","email":"aarav@example.com",
       "department":"Engineering","designation":"Backend Engineer","salary":950000,
       "date_of_joining":"2023-04-01"}'

# Search + filter + sort + paginate
curl -H "$AUTH" "$BASE/employees?q=engineer&department=Engineering&min_salary=900000&sort_by=salary&sort_order=desc&page=1&size=5"

# Partial update (admin)
curl -X PATCH $BASE/employees/1 -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"salary":1250000}'

# Delete (admin)
curl -X DELETE $BASE/employees/1 -H "$AUTH" -i

# Sign up a normal user, then watch a write get refused
curl -X POST $BASE/auth/register -H "Content-Type: application/json" \
  -d '{"email":"kaushal@example.com","full_name":"Kaushal Gupta","password":"Str0ng!Pass"}'

# Rotate the token pair
curl -X POST $BASE/auth/refresh -H "Content-Type: application/json" \
  -d "{\"refresh_token\":\"$REFRESH\"}"
```

## Where to take it next

Authentication and Kubernetes deployment are both done. The remaining items —
**Alembic migrations**, **rate limiting**, **Redis caching** on the list endpoint, and
**async SQLAlchemy** — are written up with concrete implementation sketches and the
traps in each, in **[docs/ROADMAP.md](docs/ROADMAP.md)**.

Do Alembic first: it is the only one that fixes a correctness problem rather than an
optimisation. `create_all()` creates missing tables but will never add a column, so
the first production schema change has no path forward without it — and it is also
the natural prerequisite for the Postgres migration the Kubernetes SQLite caveat
(section 10 above) points toward.
