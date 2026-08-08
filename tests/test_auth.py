"""Authentication, authorisation and token-lifecycle tests."""

import time
from datetime import timedelta

import pytest

from tests.conftest import USER

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"


def _login(client, creds):
    return client.post(LOGIN, data={"username": creds["email"], "password": creds["password"]})


# ------------------------------------------------------------ registration ---
def test_register_returns_user_without_password(anon_client):
    response = anon_client.post(REGISTER, json=USER)
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == USER["email"]
    assert body["role"] == "user"          # roles are never self-assigned
    assert body["is_active"] is True
    assert "password" not in body and "hashed_password" not in body


def test_password_is_hashed_not_stored_plaintext(anon_client, app_instance):
    from app.api.deps import get_db
    from app.repositories.user_repository import UserRepository

    anon_client.post(REGISTER, json=USER)
    generator = app_instance.dependency_overrides[get_db]()
    session = next(generator)
    try:
        stored = UserRepository(session).get_by_email(USER["email"])
        assert stored.hashed_password != USER["password"]
        assert stored.hashed_password.startswith("$2b$")   # bcrypt digest
    finally:
        generator.close()


def test_duplicate_email_returns_409(anon_client):
    anon_client.post(REGISTER, json=USER)
    response = anon_client.post(REGISTER, json=USER)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_user"


@pytest.mark.parametrize(
    "password",
    ["Ab1!", "alllowercase1!", "ALLUPPERCASE1!", "NoDigits!!", "NoSpecial123"],
    ids=["too-short", "no-upper", "no-lower", "no-digit", "no-special"],
)
def test_weak_passwords_rejected(anon_client, password):
    response = anon_client.post(REGISTER, json={**USER, "password": password})
    assert response.status_code == 422


def test_password_over_72_bytes_rejected(anon_client):
    response = anon_client.post(REGISTER, json={**USER, "password": "A1!a" * 20})
    assert response.status_code == 422


# -------------------------------------------------------------------- login ---
def test_login_returns_token_pair(anon_client):
    anon_client.post(REGISTER, json=USER)
    response = _login(anon_client, USER)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]
    assert body["expires_in"] > 0


def test_login_json_variant(anon_client):
    anon_client.post(REGISTER, json=USER)
    response = anon_client.post(
        "/api/v1/auth/login/json", json={"email": USER["email"], "password": USER["password"]}
    )
    assert response.status_code == 200


def test_wrong_password_returns_401(anon_client):
    anon_client.post(REGISTER, json=USER)
    response = anon_client.post(LOGIN, data={"username": USER["email"], "password": "Wrong@1234"})
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_unknown_email_gives_same_error_as_wrong_password(anon_client):
    anon_client.post(REGISTER, json=USER)
    unknown = anon_client.post(LOGIN, data={"username": "nobody@test.com", "password": "Any@12345"})
    wrong = anon_client.post(LOGIN, data={"username": USER["email"], "password": "Wrong@1234"})
    # Identical responses - the API must not reveal which emails are registered.
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"] == wrong.json()["error"]


# ---------------------------------------------------------- protected routes ---
def test_protected_route_without_token_returns_401(anon_client):
    response = anon_client.get("/api/v1/employees")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_protected_route_with_garbage_token(anon_client):
    response = anon_client.get(
        "/api/v1/employees", headers={"Authorization": "Bearer not-a-real-jwt"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_expired_access_token_returns_401(anon_client, monkeypatch):
    anon_client.post(REGISTER, json=USER)
    from app.core import security

    # Issue a token that expired one second ago.
    token, _, _ = security._create_token(
        subject="1", token_type="access", expires_delta=timedelta(seconds=-1)
    )
    response = anon_client.get("/api/v1/employees", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


def test_refresh_token_rejected_at_a_protected_route(anon_client):
    """A refresh token must not work as an access token - that's what `type` is for."""
    anon_client.post(REGISTER, json=USER)
    refresh_token = _login(anon_client, USER).json()["refresh_token"]
    response = anon_client.get(
        "/api/v1/employees", headers={"Authorization": f"Bearer {refresh_token}"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_me_endpoint(user_client):
    body = user_client.get("/api/v1/auth/me").json()
    assert body["email"] == USER["email"]
    assert body["role"] == "user"


# ----------------------------------------------------------- role-based access ---
def test_user_can_read_employees(user_client, client, sample_payload):
    client.post("/api/v1/employees", json=sample_payload)
    assert user_client.get("/api/v1/employees").status_code == 200


def test_user_cannot_create_employee(user_client, sample_payload):
    response = user_client.post("/api/v1/employees", json=sample_payload)
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "permission_denied"
    assert body["error"]["details"]["required_roles"] == ["admin"]


def test_user_cannot_delete_employee(user_client, client, sample_payload):
    employee_id = client.post("/api/v1/employees", json=sample_payload).json()["id"]
    assert user_client.delete(f"/api/v1/employees/{employee_id}").status_code == 403


def test_admin_can_create_employee(client, sample_payload):
    assert client.post("/api/v1/employees", json=sample_payload).status_code == 201


def test_user_cannot_list_accounts(user_client):
    assert user_client.get("/api/v1/users").status_code == 403


def test_admin_can_list_accounts(client):
    body = client.get("/api/v1/users").json()
    assert body["meta"]["total"] >= 1


def test_admin_can_promote_user(client, anon_client):
    anon_client.post(REGISTER, json=USER)
    user_id = client.get(f"/api/v1/users?search={USER['email']}").json()["items"][0]["id"]
    response = client.patch(f"/api/v1/users/{user_id}/role", json={"role": "admin"})
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_admin_cannot_demote_self(client, admin_tokens):
    me_id = client.get("/api/v1/auth/me").json()["id"]
    assert client.patch(f"/api/v1/users/{me_id}/role", json={"role": "user"}).status_code == 403


def test_deactivated_user_is_locked_out(client, anon_client, user_tokens):
    user_id = client.get(f"/api/v1/users?search={USER['email']}").json()["items"][0]["id"]
    status_response = client.patch(f"/api/v1/users/{user_id}/status", json={"is_active": False})
    assert status_response.status_code == 200

    response = anon_client.get(
        "/api/v1/employees", headers={"Authorization": f"Bearer {user_tokens['access_token']}"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "inactive_user"


# --------------------------------------------------------- refresh lifecycle ---
def test_refresh_returns_a_new_pair(anon_client):
    anon_client.post(REGISTER, json=USER)
    tokens = _login(anon_client, USER).json()
    time.sleep(1)  # ensure a different `iat`, so the new access token differs
    response = anon_client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert response.status_code == 200
    new_tokens = response.json()
    assert new_tokens["refresh_token"] != tokens["refresh_token"]  # rotated
    assert new_tokens["access_token"] != tokens["access_token"]


def test_rotated_refresh_token_cannot_be_reused(anon_client):
    anon_client.post(REGISTER, json=USER)
    original = _login(anon_client, USER).json()["refresh_token"]
    anon_client.post(REFRESH, json={"refresh_token": original})           # burns it

    response = anon_client.post(REFRESH, json={"refresh_token": original})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_revoked"


def test_reuse_detection_revokes_the_whole_family(anon_client):
    """Replaying an old token must kill the new one too - the family is compromised."""
    anon_client.post(REGISTER, json=USER)
    first = _login(anon_client, USER).json()["refresh_token"]
    second = anon_client.post(REFRESH, json={"refresh_token": first}).json()["refresh_token"]

    anon_client.post(REFRESH, json={"refresh_token": first})   # replay -> triggers detection

    response = anon_client.post(REFRESH, json={"refresh_token": second})
    assert response.status_code == 401


def test_access_token_rejected_at_refresh_endpoint(anon_client):
    anon_client.post(REGISTER, json=USER)
    access_token = _login(anon_client, USER).json()["access_token"]
    response = anon_client.post(REFRESH, json={"refresh_token": access_token})
    assert response.status_code == 401


def test_logout_revokes_the_refresh_token(anon_client):
    anon_client.post(REGISTER, json=USER)
    tokens = _login(anon_client, USER).json()
    refresh_token = tokens["refresh_token"]
    logout_response = anon_client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})
    assert logout_response.status_code == 200
    refresh_response = anon_client.post(REFRESH, json={"refresh_token": refresh_token})
    assert refresh_response.status_code == 401


def test_logout_all_revokes_every_session(anon_client, user_client):
    session_two = _login(anon_client, USER).json()
    assert user_client.post("/api/v1/auth/logout-all").status_code == 200
    refresh_token = session_two["refresh_token"]
    refresh_response = anon_client.post(REFRESH, json={"refresh_token": refresh_token})
    assert refresh_response.status_code == 401


# --------------------------------------------------------- password change ---
def test_change_password_and_relogin(anon_client, user_client):
    new_password = "Brand@New9999"
    response = user_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": USER["password"], "new_password": new_password},
    )
    assert response.status_code == 200
    assert _login(anon_client, USER).status_code == 401     # old password dead
    assert anon_client.post(
        LOGIN, data={"username": USER["email"], "password": new_password}
    ).status_code == 200


def test_change_password_with_wrong_current_password(user_client):
    response = user_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "Nope@12345", "new_password": "Brand@New9999"},
    )
    assert response.status_code == 401


def test_change_password_revokes_sessions(anon_client, user_client, user_tokens):
    user_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": USER["password"], "new_password": "Brand@New9999"},
    )
    response = anon_client.post(REFRESH, json={"refresh_token": user_tokens["refresh_token"]})
    assert response.status_code == 401


# --------------------------------------------------------------- swagger ---
def test_openapi_documents_the_security_scheme(anon_client):
    schema = anon_client.get("/openapi.json").json()
    assert "OAuth2PasswordBearer" in schema["components"]["securitySchemes"]
    scheme = schema["components"]["securitySchemes"]["OAuth2PasswordBearer"]
    assert scheme["type"] == "oauth2"
    assert scheme["flows"]["password"]["tokenUrl"].endswith("/auth/login")
