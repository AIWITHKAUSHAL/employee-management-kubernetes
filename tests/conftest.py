"""Test fixtures.

The whole app runs against a throwaway SQLite file. Because the DB session is a
dependency, swapping it is a one-line `dependency_overrides` call - that is the
practical payoff of the DI layer.
"""

import os
import tempfile
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Configure the environment before any app module is imported.
_DB_FD, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(_DB_FD)
os.environ["SEED_ON_STARTUP"] = "false"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"
os.environ["SECRET_KEY"] = "test-secret-key-not-used-anywhere-real-0123456789"
os.environ["ENVIRONMENT"] = "test"
os.environ["BCRYPT_ROUNDS"] = "4"  # keep the suite fast; production uses 12

from app.api.deps import get_db  # noqa: E402
from app.db.database import Base  # noqa: E402
from app.main import create_app  # noqa: E402

ADMIN = {"email": "admin@test.com", "full_name": "Admin User", "password": "Admin@12345"}
USER = {"email": "user@test.com", "full_name": "Normal User", "password": "User@12345"}


@pytest.fixture()
def app_instance() -> Generator:
    """A fresh app + empty database for every test."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db() -> Generator[Session, None, None]:
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    yield app

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    os.unlink(path)


@pytest.fixture()
def anon_client(app_instance) -> Generator[TestClient, None, None]:
    """Unauthenticated client."""
    with TestClient(app_instance) as test_client:
        yield test_client


def _register_and_login(client: TestClient, credentials: dict, promote_with: str | None = None):
    client.post("/api/v1/auth/register", json=credentials)
    response = client.post(
        "/api/v1/auth/login",
        data={"username": credentials["email"], "password": credentials["password"]},
    )
    return response.json()


@pytest.fixture()
def admin_tokens(anon_client: TestClient) -> dict:
    """First registered account is promoted to admin directly in the DB."""
    from app.models.user import Role
    from app.repositories.user_repository import UserRepository

    anon_client.post("/api/v1/auth/register", json=ADMIN)

    # Promote via the repository - there is no self-service route for this, by design.
    override = anon_client.app.dependency_overrides[get_db]
    generator = override()
    session = next(generator)
    try:
        repo = UserRepository(session)
        user = repo.get_by_email(ADMIN["email"])
        user.role = Role.ADMIN.value
        repo.save(user)
    finally:
        generator.close()

    response = anon_client.post(
        "/api/v1/auth/login", data={"username": ADMIN["email"], "password": ADMIN["password"]}
    )
    assert response.status_code == 200, response.json()
    return response.json()


@pytest.fixture()
def user_tokens(anon_client: TestClient) -> dict:
    return _register_and_login(anon_client, USER)


@pytest.fixture()
def client(app_instance, admin_tokens) -> Generator[TestClient, None, None]:
    """Admin-authenticated client - the default for employee CRUD tests."""
    with TestClient(
        app_instance, headers={"Authorization": f"Bearer {admin_tokens['access_token']}"}
    ) as test_client:
        yield test_client


@pytest.fixture()
def user_client(app_instance, user_tokens) -> Generator[TestClient, None, None]:
    """Regular-user client - read access only."""
    with TestClient(
        app_instance, headers={"Authorization": f"Bearer {user_tokens['access_token']}"}
    ) as test_client:
        yield test_client


@pytest.fixture()
def sample_payload() -> dict:
    return {
        "employee_code": "EMP-2001",
        "full_name": "Aarav Sharma",
        "email": "aarav.sharma@example.com",
        "phone": "+91 9876543210",
        "department": "Engineering",
        "designation": "Backend Engineer",
        "salary": 950000,
        "status": "Active",
        "date_of_joining": "2023-04-01",
    }
