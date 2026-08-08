# Authentication & Authorisation

JWT bearer authentication with the OAuth2 password flow, bcrypt password hashing,
rotating refresh tokens with reuse detection, and two-role access control.

---

## The flow

```
                 ┌──────────────────────────────────────────────┐
                 │  POST /auth/register    (email + password)   │
                 │  → bcrypt hash stored, role = "user"         │
                 └───────────────────┬──────────────────────────┘
                                     ▼
   ┌─────────────────────────────────────────────────────────────┐
   │  POST /auth/login   (OAuth2 form: username = email)         │
   │  → access_token  (JWT, 15 min, stateless)                   │
   │  → refresh_token (JWT,  7 days, recorded in the DB)         │
   └───────────────┬─────────────────────────────┬───────────────┘
                   ▼                             ▼
   ┌───────────────────────────┐   ┌─────────────────────────────┐
   │ Authorization: Bearer …   │   │ POST /auth/refresh          │
   │ → get_current_user        │   │ → old token revoked         │
   │ → RoleChecker             │   │ → brand-new pair issued     │
   └───────────────────────────┘   │ → replay ⇒ revoke ALL       │
                                   └─────────────────────────────┘
```

## Why two tokens

| | Access token | Refresh token |
|---|---|---|
| Lifetime | 15 minutes | 7 days |
| Sent to | Every protected route | Only `/auth/refresh` |
| Storage | Stateless — nothing in the DB | Row in `refresh_tokens` (SHA-256 digest) |
| If stolen | Attacker gets ≤15 minutes | Detected on first replay, all sessions killed |

A stateless access token means no DB hit per request. But "stateless" also means
"cannot be revoked" — so it must be short-lived. The refresh token is the part you
*can* revoke, which is why it is the one that gets recorded server-side.

## Security decisions worth defending

**Passwords are bcrypt, cost 12.** Bcrypt is deliberately slow and the salt lives
inside the digest, so identical passwords produce different hashes. Cost 12 costs
roughly 250 ms per hash on modern hardware — the login timings in the test output
show exactly that. `needs_rehash()` transparently upgrades old digests when the
cost policy rises.

**The 72-byte limit is enforced, not ignored.** Bcrypt silently truncates past 72
bytes, so a 100-character passphrase would have its last 28 characters do nothing.
The schema rejects it instead of quietly weakening the password.

**Login timing does not leak account existence.** When the email is unknown, the
service calls `fake_verify()` — a bcrypt check against a dummy hash — so a missing
account costs the same milliseconds as a wrong password. Both return the identical
`invalid_credentials` body. A test asserts the two responses are byte-identical.

**Every token carries a `type` claim.** Without it, a refresh token works as an
access token (same signature, same key) and a 7-day credential becomes a 7-day
session. Two tests cover both directions of this.

**Refresh tokens rotate, and replay is treated as a breach.** Each refresh burns
the presented token and issues a new one. If a burned token comes back, the only
explanations are theft or a broken client — so every session for that user is
revoked. This is the OAuth 2.0 BCP's recommended detection strategy, and it is why
the `refresh_tokens` table exists at all.

**Refresh tokens are stored as SHA-256 digests.** A leaked database dump yields no
usable credentials. Bcrypt would be wrong here: the token already has 200+ bits of
entropy, so there is nothing to brute-force, and lookup needs to be an indexed
equality match rather than a 250 ms comparison.

**Role changes revoke sessions.** Demoting an admin is meaningless if their existing
access token still carries `"role": "admin"` for another 15 minutes. Same for
deactivation and password changes.

**Admins cannot demote or deactivate themselves.** Prevents the last admin locking
everyone out of the admin surface.

**`SECRET_KEY` is guarded at startup.** With `ENVIRONMENT=production` the app refuses
to boot on the default key, a key under 32 characters, or `CORS_ORIGINS="*"`. A
misconfiguration becomes a crash at deploy time instead of a breach later.

## Role model

| Role | Employees (read) | Employees (write) | `/users` admin routes |
|---|---|---|---|
| `user` | ✅ | ❌ 403 | ❌ 403 |
| `admin` | ✅ | ✅ | ✅ |

Enforced by a callable dependency, not by `if` statements inside handlers:

```python
class RoleChecker:
    def __init__(self, *allowed_roles: Role) -> None:
        self.allowed_roles = {role.value for role in allowed_roles}

    def __call__(self, user: ActiveUser) -> User:
        if user.role not in self.allowed_roles:
            raise PermissionDeniedError(required=sorted(self.allowed_roles))
        return user

require_admin = RoleChecker(Role.ADMIN)
AdminOnly = Depends(require_admin)
```

Applied per-route or per-router:

```python
@router.delete("/{employee_id}", dependencies=[AdminOnly])       # one route
router = APIRouter(prefix="/users", dependencies=[AdminOnly])    # every route
```

The 403 body tells the client what was required, which is far more useful than a
bare "Forbidden":

```json
{"success": false,
 "error": {"code": "permission_denied",
           "message": "You do not have permission to perform this action.",
           "details": {"required_roles": ["admin"]}},
 "request_id": "149aa11a-..."}
```

## 401 vs 403 — they are different questions

* **401** — *we do not know who you are.* Missing, malformed, or expired token.
  Always sent with `WWW-Authenticate: Bearer`. The client should re-authenticate.
* **403** — *we know exactly who you are, and the answer is no.* Wrong role, or a
  deactivated account. Retrying with the same credentials will never work.

Collapsing these into one status is a common bug: the client cannot tell whether
to refresh the token or show "ask your admin for access".

## Routes

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/auth/register` | none | Self-service signup (always role `user`) |
| `POST` | `/auth/login` | none | OAuth2 password flow (form-encoded) |
| `POST` | `/auth/login/json` | none | Same, JSON body — for SPAs and mobile |
| `POST` | `/auth/refresh` | refresh token | Rotate; returns a new pair |
| `POST` | `/auth/logout` | refresh token | Revoke this session |
| `POST` | `/auth/logout-all` | access token | Revoke every session |
| `GET` | `/auth/me` | access token | Current account |
| `POST` | `/auth/change-password` | access token | Requires current password; revokes all sessions |
| `GET` | `/users` | **admin** | List accounts (paginated, searchable) |
| `POST` | `/users` | **admin** | Create an account with an explicit role |
| `PATCH` | `/users/{id}/role` | **admin** | Promote / demote |
| `PATCH` | `/users/{id}/status` | **admin** | Activate / deactivate |

## Using it

### Swagger

Click **Authorize**, enter the email as *username* and the password. Swagger posts
to `/auth/login` and attaches the bearer token to every subsequent "Try it out"
call — that is what `OAuth2PasswordBearer(tokenUrl=...)` buys you.

Dev bootstrap account: `admin@example.com` / `Admin@12345`.

### curl

```bash
# Log in (note: form-encoded, and the field is called `username`)
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -d "username=admin@example.com&password=Admin@12345" | jq -r .access_token)

# Call a protected route
curl http://localhost:8000/api/v1/employees -H "Authorization: Bearer $TOKEN"

# Refresh
curl -X POST http://localhost:8000/api/v1/auth/refresh \
  -H "Content-Type: application/json" -d "{\"refresh_token\":\"$REFRESH\"}"
```

## Where to store tokens on the client

Not a backend decision, but the question always follows:

| Storage | XSS-safe | CSRF-safe | Verdict |
|---|---|---|---|
| `localStorage` | ❌ any injected script can read it | ✅ | Common, and the usual way tokens leak |
| In-memory (JS variable) | ✅ | ✅ | Best for the access token; lost on refresh |
| `httpOnly` `Secure` `SameSite=Strict` cookie | ✅ | ✅ | Best for the refresh token |

The usual production shape: access token in memory, refresh token in an httpOnly
cookie, silent refresh on page load.
