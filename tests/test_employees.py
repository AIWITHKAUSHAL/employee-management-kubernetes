"""End-to-end tests covering CRUD, search, filter, sort, paginate and errors."""


def _create(client, payload, **overrides):
    body = {**payload, **overrides}
    return client.post("/api/v1/employees", json=body)


# ----------------------------------------------------------------- CRUD ---
def test_create_employee(client, sample_payload):
    response = _create(client, sample_payload)
    assert response.status_code == 201
    body = response.json()
    assert body["employee_code"] == "EMP-2001"
    assert body["email"] == "aarav.sharma@example.com"
    assert "id" in body and body["id"] > 0


def test_get_employee(client, sample_payload):
    employee_id = _create(client, sample_payload).json()["id"]
    response = client.get(f"/api/v1/employees/{employee_id}")
    assert response.status_code == 200
    assert response.json()["full_name"] == "Aarav Sharma"


def test_get_missing_employee_returns_404_envelope(client):
    response = client.get("/api/v1/employees/9999")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "employee_not_found"
    assert body["request_id"]


def test_patch_employee(client, sample_payload):
    employee_id = _create(client, sample_payload).json()["id"]
    response = client.patch(f"/api/v1/employees/{employee_id}", json={"salary": 1250000})
    assert response.status_code == 200
    assert response.json()["salary"] == 1250000


def test_put_replaces_employee(client, sample_payload):
    employee_id = _create(client, sample_payload).json()["id"]
    replacement = {k: v for k, v in sample_payload.items() if k != "employee_code"}
    replacement["designation"] = "Staff Engineer"
    response = client.put(f"/api/v1/employees/{employee_id}", json=replacement)
    assert response.status_code == 200
    assert response.json()["designation"] == "Staff Engineer"


def test_delete_employee(client, sample_payload):
    employee_id = _create(client, sample_payload).json()["id"]
    assert client.delete(f"/api/v1/employees/{employee_id}").status_code == 204
    assert client.get(f"/api/v1/employees/{employee_id}").status_code == 404


# ----------------------------------------------------------- validation ---
def test_invalid_email_returns_422(client, sample_payload):
    response = _create(client, sample_payload, email="not-an-email")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_negative_salary_rejected(client, sample_payload):
    assert _create(client, sample_payload, salary=-1).status_code == 422


def test_future_joining_date_rejected(client, sample_payload):
    assert _create(client, sample_payload, date_of_joining="2099-01-01").status_code == 422


def test_bad_employee_code_rejected(client, sample_payload):
    assert _create(client, sample_payload, employee_code="XYZ-1").status_code == 422


def test_empty_patch_rejected(client, sample_payload):
    employee_id = _create(client, sample_payload).json()["id"]
    assert client.patch(f"/api/v1/employees/{employee_id}", json={}).status_code == 422


def test_duplicate_email_returns_409(client, sample_payload):
    _create(client, sample_payload)
    response = _create(client, sample_payload, employee_code="EMP-2002")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "duplicate_employee"


# ------------------------------------ search / filter / sort / paginate ---
NATO = [
    "Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel",
    "India", "Juliet", "Kilo", "Lima", "Mike", "November", "Oscar",
]


def _seed_many(client, sample_payload, count=15):
    """Create `count` employees with predictable names, salaries and departments."""
    for i in range(count):
        response = _create(
            client,
            sample_payload,
            employee_code=f"EMP-3{i:03d}",
            email=f"user{i}@example.com",
            full_name=f"{NATO[i]} Tester",
            salary=400000 + i * 50000,
            department="Engineering" if i % 2 == 0 else "Sales",
        )
        assert response.status_code == 201, response.json()


def test_pagination(client, sample_payload):
    _seed_many(client, sample_payload)
    response = client.get("/api/v1/employees?page=2&size=5")
    body = response.json()
    assert response.status_code == 200
    assert len(body["items"]) == 5
    assert body["meta"] == {
        "page": 2, "size": 5, "total": 15, "total_pages": 3,
        "has_next": True, "has_prev": True,
    }


def test_search(client, sample_payload):
    _seed_many(client, sample_payload)
    body = client.get("/api/v1/employees?q=charlie").json()
    assert body["meta"]["total"] == 1
    assert body["items"][0]["full_name"] == "Charlie Tester"


def test_filter_by_department_and_salary(client, sample_payload):
    _seed_many(client, sample_payload)
    body = client.get("/api/v1/employees?department=Sales&min_salary=600000").json()
    assert body["meta"]["total"] > 0
    assert all(e["department"] == "Sales" and e["salary"] >= 600000 for e in body["items"])


def test_sorting_desc(client, sample_payload):
    _seed_many(client, sample_payload)
    items = client.get("/api/v1/employees?sort_by=salary&sort_order=desc&size=100").json()["items"]
    salaries = [e["salary"] for e in items]
    assert salaries == sorted(salaries, reverse=True)


def test_invalid_sort_field_returns_400(client):
    response = client.get("/api/v1/employees?sort_by=drop_table")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_sort_field"


def test_page_size_limit_enforced(client):
    assert client.get("/api/v1/employees?size=5000").status_code == 422


def test_stats_endpoint(client, sample_payload):
    _seed_many(client, sample_payload)
    body = client.get("/api/v1/employees/stats").json()
    assert body["total_employees"] == 15
    assert {d["department"] for d in body["by_department"]} == {"Engineering", "Sales"}


# ---------------------------------------------------------------- misc ---
def test_health(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    assert client.get("/api/v1/health/ready").json()["database"] == "reachable"


def test_request_id_header_present(client):
    assert client.get("/api/v1/health").headers.get("X-Request-ID")


def test_openapi_schema_generated(client):
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "Employee Management API"
    assert "/api/v1/employees" in schema["paths"]
