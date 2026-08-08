"""Employee routes.

Thin controllers: validate (Pydantic) -> delegate (service) -> serialise
(response_model). No business logic and no try/except lives here - the global
handlers turn domain exceptions into HTTP responses.
"""

from fastapi import APIRouter, Path, status

from app.api.deps import (
    AdminOnly,
    Authenticated,
    EmployeeServiceDep,
    Filters,
    Pagination,
    Sorting,
)
from app.schemas.common import ErrorResponse, Page
from app.schemas.employee import (
    EmployeeCreate,
    EmployeeRead,
    EmployeeReplace,
    EmployeeStats,
    EmployeeUpdate,
)

# Router-level dependency: every route below requires a valid, active bearer
# token. Write routes add an admin check on top.
router = APIRouter(
    prefix="/employees",
    tags=["Employees"],
    dependencies=[Authenticated],
    responses={
        401: {"model": ErrorResponse, "description": "Not authenticated"},
        403: {"model": ErrorResponse, "description": "Account inactive"},
        422: {"model": ErrorResponse, "description": "Validation error"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
)

EmployeeId = Path(..., gt=0, description="Primary key of the employee.", examples=[1])


@router.post(
    "",
    response_model=EmployeeRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminOnly],
    summary="Create an employee (admin)",
    description=(
        "Registers a new employee.\n\n"
        "`employee_code` and `email` must be unique; a clash returns **409 Conflict**."
    ),
    responses={
        403: {"model": ErrorResponse, "description": "Admin role required"},
        409: {"model": ErrorResponse, "description": "Duplicate code or email"},
    },
)
def create_employee(payload: EmployeeCreate, service: EmployeeServiceDep) -> EmployeeRead:
    return service.create(payload)


@router.get(
    "",
    response_model=Page[EmployeeRead],
    summary="List employees (search + filter + sort + paginate)",
    description=(
        "Returns a paginated page of employees.\n\n"
        "- **Search**: `?q=aarav` matches name, email, designation or code.\n"
        "- **Filter**: `?department=Engineering&status=Active&min_salary=500000`\n"
        "- **Sort**: `?sort_by=salary&sort_order=desc`\n"
        "- **Paginate**: `?page=2&size=20`\n\n"
        "All parameters combine with AND."
    ),
    responses={400: {"model": ErrorResponse, "description": "Unsupported sort field"}},
)
def list_employees(
    service: EmployeeServiceDep,
    pagination: Pagination,
    sorting: Sorting,
    filters: Filters,
) -> Page[EmployeeRead]:
    return service.list(
        page=pagination.page,
        size=pagination.size,
        sort_by=sorting.sort_by,
        sort_order=sorting.sort_order,
        filters=filters.as_dict(),
    )


@router.get(
    "/search",
    response_model=Page[EmployeeRead],
    summary="Search employees",
    description=(
        "Convenience alias for `GET /employees` where the free-text query is required. "
        "Accepts the same filter, sort and pagination parameters."
    ),
)
def search_employees(
    service: EmployeeServiceDep,
    pagination: Pagination,
    sorting: Sorting,
    filters: Filters,
) -> Page[EmployeeRead]:
    return service.list(
        page=pagination.page,
        size=pagination.size,
        sort_by=sorting.sort_by,
        sort_order=sorting.sort_order,
        filters=filters.as_dict(),
    )


@router.get(
    "/stats",
    response_model=EmployeeStats,
    summary="Head-count and average salary per department",
)
def employee_stats(service: EmployeeServiceDep) -> EmployeeStats:
    return service.stats()


@router.get(
    "/{employee_id}",
    response_model=EmployeeRead,
    summary="Get one employee by id",
    responses={404: {"model": ErrorResponse, "description": "Employee not found"}},
)
def get_employee(service: EmployeeServiceDep, employee_id: int = EmployeeId) -> EmployeeRead:
    return service.get(employee_id)


@router.put(
    "/{employee_id}",
    response_model=EmployeeRead,
    dependencies=[AdminOnly],
    summary="Replace an employee (admin, full update)",
    description="Every field must be supplied. `employee_code` is immutable.",
    responses={
        403: {"model": ErrorResponse, "description": "Admin role required"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {"model": ErrorResponse, "description": "Email already in use"},
    },
)
def replace_employee(
    payload: EmployeeReplace,
    service: EmployeeServiceDep,
    employee_id: int = EmployeeId,
) -> EmployeeRead:
    return service.replace(employee_id, payload)


@router.patch(
    "/{employee_id}",
    response_model=EmployeeRead,
    dependencies=[AdminOnly],
    summary="Update an employee (admin, partial update)",
    description="Send only the fields you want to change. At least one field is required.",
    responses={
        403: {"model": ErrorResponse, "description": "Admin role required"},
        404: {"model": ErrorResponse, "description": "Employee not found"},
        409: {"model": ErrorResponse, "description": "Email already in use"},
    },
)
def update_employee(
    payload: EmployeeUpdate,
    service: EmployeeServiceDep,
    employee_id: int = EmployeeId,
) -> EmployeeRead:
    return service.update(employee_id, payload)


@router.delete(
    "/{employee_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminOnly],
    summary="Delete an employee (admin)",
    responses={404: {"model": ErrorResponse, "description": "Employee not found"}},
)
def delete_employee(service: EmployeeServiceDep, employee_id: int = EmployeeId) -> None:
    service.delete(employee_id)
