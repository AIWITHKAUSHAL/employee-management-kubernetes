# Roadmap — the remaining four

Authentication is now built (see `AUTHENTICATION.md`). These are the other four
items, each with the concrete shape it takes *in this codebase*. Every one is a
local change, because the layering already isolates the thing it touches.

Rough ordering by value-per-hour: **Alembic → rate limiting → Redis caching → async**.

---

## 1. Alembic migrations — do this first

`Base.metadata.create_all()` creates tables that do not exist. It will never add a
column, change a type, or backfill data. The first time you rename a field in
production, you have no path forward. Alembic is the only item here that is a
correctness problem rather than an optimisation.

```bash
pip install alembic
alembic init -t async alembic   # or plain `alembic init alembic` for sync
```

`alembic/env.py` — point it at your metadata and your settings:

```python
from app.core.config import settings
from app.db.database import Base
from app.models import employee, user   # noqa: F401 — registers every mapper

config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
target_metadata = Base.metadata
```

```bash
alembic revision --autogenerate -m "employees, users, refresh_tokens"
alembic upgrade head
```

Then delete `create_tables()` from the lifespan and run migrations at deploy time —
as a Kubernetes init container, a compose `command`, or a release step. Not on
app startup: with two replicas, both would race the same migration.

**Autogenerate is a draft, not an answer.** It does not see server defaults, index
renames, or anything needing a data backfill. Read every generated migration, and
write the `downgrade()` even when you think you will never use it.

---

## 2. Rate limiting

Right now `/auth/login` accepts unlimited attempts. Bcrypt at cost 12 makes each
guess expensive for the attacker — and also for your CPU, which makes the login
endpoint a denial-of-service target as well as a credential-stuffing one.

```bash
pip install slowapi
```

```python
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # keep your envelope

@router.post("/login")
@limiter.limit("5/minute")
def login(request: Request, form_data: ..., service: AuthServiceDep) -> TokenPair: ...
```

Suggested limits: login `5/minute`, register `3/hour`, refresh `20/minute`,
everything else `200/minute`.

Two things to get right:

* **Key on more than the IP.** Everyone behind one corporate NAT shares an IP. For
  login, key on `f"{ip}:{form.username}"` so one user's failures do not lock out
  their colleagues.
* **Behind a proxy, `get_remote_address` returns the proxy.** Add
  `ProxyHeadersMiddleware` and only trust `X-Forwarded-For` from known proxy IPs —
  otherwise the header is client-controlled and the limit is trivially bypassed.

Multi-replica deployments need Redis-backed storage (`storage_uri="redis://..."`),
or each replica enforces its own separate quota.

---

## 3. Redis caching on the list endpoint

Worth doing only once you have measured it. `GET /employees` is already an indexed
query returning ≤100 rows — SQLite answers it in ~15 ms. Cache it because the
endpoint is hot, not because caching sounds production-ready.

```python
key = "employees:" + hashlib.sha256(str(sorted(request.query_params.multi_items())).encode()).hexdigest()
```

The cache belongs in the **service** layer, not the router — that way it applies
however the service is called, and the repository stays a pure data-access module.

**Invalidation is the hard part.** Any create/update/delete must drop every cached
list page:

```python
async def _invalidate(self) -> None:
    async for key in redis.scan_iter("employees:*"):
        await redis.delete(key)
```

Use `scan_iter`, never `KEYS` — `KEYS` blocks the entire Redis server.

Honest assessment: a 60-second TTL with no invalidation at all is simpler, and for
an employee directory nobody notices a minute of staleness. Reach for explicit
invalidation only when they would.

**Never cache authenticated responses without the identity in the key.** If a
`user`-scoped response gets served to an `admin` — or worse, the reverse — you have
built a data-leak. Include the user id or role in the cache key.

---

## 4. Async SQLAlchemy

The lowest-value item on this list, and the most invasive. FastAPI already runs
`def` handlers in a thread pool, so the current code does not block the event loop.
Async wins when you have many concurrent requests each waiting on I/O — it does not
make a single query faster.

```bash
pip install "sqlalchemy[asyncio]" aiosqlite  # or asyncpg for Postgres
```

```python
engine = create_async_engine(settings.DATABASE_URL)          # postgresql+asyncpg://
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
```

Then `async def` through the repository, service and routes, with `await session.execute(...)`
and `await session.commit()`.

Three traps:

* **Lazy loading raises.** `user.refresh_tokens` triggers implicit IO, which async
  SQLAlchemy forbids. Use `selectinload()` explicitly.
* **One blocking call poisons the whole event loop.** A single `requests.get()` or
  `time.sleep()` in an async handler stalls every concurrent request on that worker —
  worse than the sync version you replaced.
* **`bcrypt.hashpw` is 250 ms of CPU.** In an async login handler it blocks the loop.
  Wrap it: `await run_in_threadpool(hash_password, pw)`.

Do this when profiling shows event-loop starvation. Not before.

---

## Also worth doing, roughly in this order

| Item | Why |
|---|---|
| **Structured audit log** | Who deleted employee 42, and when. A separate append-only table, not the app log. |
| **Soft delete** | `deleted_at` instead of `DELETE`. HR data is rarely genuinely deletable. |
| **Email verification** | Registration currently trusts any address. |
| **Password reset** | Single-use, short-TTL token; same rotation machinery as refresh tokens. |
| **CI pipeline** | `ruff check` + `pytest` + `docker build` on every push. |
| **Test coverage gate** | `pytest --cov=app --cov-fail-under=85`. |
| **`/metrics`** | `prometheus-fastapi-instrumentator` — one line, and you can see p99 latency. |
| **Cursor pagination** | Offset pagination degrades past ~100k rows. |
| **Keyset for exports** | `GET /employees/export` streaming CSV, so nobody paginates 50k rows by hand. |
| **Refresh-token cleanup job** | `purge_expired_tokens()` already exists — schedule it. |
