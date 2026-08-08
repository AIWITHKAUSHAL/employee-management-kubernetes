"""Business logic layer.

Routers stay thin: they parse/validate input and hand it to this service.
The service owns the rules (uniqueness, sort whitelist, logging) and raises
domain exceptions - it never returns HTTP responses.
"""

from typing import Any

from app.core.exceptions import (
    DuplicateEmployeeError,
    EmployeeNotFoundError,
    InvalidSortFieldError,
)
from app.core.logging_config import get_logger
from app.models.employee import Employee
from app.repositories.employee_repository import SORTABLE_FIELDS, EmployeeRepository
from app.schemas.common import Page
from app.schemas.employee import (
    DepartmentStat,
    EmployeeCreate,
    EmployeeRead,
    EmployeeReplace,
    EmployeeStats,
    EmployeeUpdate,
)

logger = get_logger(__name__)


class EmployeeService:
    def __init__(self, repository: EmployeeRepository) -> None:
        self.repository = repository

    # ------------------------------------------------------------------ read
    def get(self, employee_id: int) -> EmployeeRead:
        employee = self.repository.get_by_id(employee_id)
        if employee is None:
            raise EmployeeNotFoundError(employee_id)
        return EmployeeRead.model_validate(employee)

    def list(
        self,
        *,
        page: int,
        size: int,
        sort_by: str,
        sort_order: str,
        filters: dict[str, Any],
    ) -> Page[EmployeeRead]:
        if sort_by not in SORTABLE_FIELDS:
            raise InvalidSortFieldError(sort_by, list(SORTABLE_FIELDS))

        rows, total = self.repository.list_paginated(
            page=page, size=size, sort_by=sort_by, sort_order=sort_order, **filters
        )
        logger.info(
            "Listed employees",
            extra={"ctx_total": total, "ctx_page": page, "ctx_filters": filters},
        )
        items = [EmployeeRead.model_validate(row) for row in rows]
        return Page.create(items=items, total=total, page=page, size=size)

    def stats(self) -> EmployeeStats:
        rows = self.repository.department_stats()
        return EmployeeStats(
            total_employees=self.repository.count(),
            by_department=[
                DepartmentStat(
                    department=dept, employee_count=count, average_salary=round(avg, 2)
                )
                for dept, count, avg in rows
            ],
        )

    # ----------------------------------------------------------------- write
    def create(self, payload: EmployeeCreate) -> EmployeeRead:
        self._ensure_unique_code(payload.employee_code)
        self._ensure_unique_email(payload.email)

        employee = Employee(**payload.model_dump())
        created = self.repository.create(employee)
        logger.info("Employee created", extra={"ctx_employee_id": created.id})
        return EmployeeRead.model_validate(created)

    def replace(self, employee_id: int, payload: EmployeeReplace) -> EmployeeRead:
        employee = self.repository.get_by_id(employee_id)
        if employee is None:
            raise EmployeeNotFoundError(employee_id)

        self._ensure_unique_email(payload.email, exclude_id=employee_id)
        updated = self.repository.update(employee, payload.model_dump())
        logger.info("Employee replaced", extra={"ctx_employee_id": employee_id})
        return EmployeeRead.model_validate(updated)

    def update(self, employee_id: int, payload: EmployeeUpdate) -> EmployeeRead:
        employee = self.repository.get_by_id(employee_id)
        if employee is None:
            raise EmployeeNotFoundError(employee_id)

        data = payload.model_dump(exclude_unset=True)
        if "email" in data:
            self._ensure_unique_email(data["email"], exclude_id=employee_id)

        updated = self.repository.update(employee, data)
        logger.info(
            "Employee updated",
            extra={"ctx_employee_id": employee_id, "ctx_fields": list(data)},
        )
        return EmployeeRead.model_validate(updated)

    def delete(self, employee_id: int) -> None:
        employee = self.repository.get_by_id(employee_id)
        if employee is None:
            raise EmployeeNotFoundError(employee_id)
        self.repository.delete(employee)
        logger.info("Employee deleted", extra={"ctx_employee_id": employee_id})

    # ------------------------------------------------------------ guardrails
    def _ensure_unique_code(self, code: str) -> None:
        if self.repository.get_by_code(code):
            raise DuplicateEmployeeError("employee_code", code)

    def _ensure_unique_email(self, email: str, exclude_id: int | None = None) -> None:
        existing = self.repository.get_by_email(email)
        if existing and existing.id != exclude_id:
            raise DuplicateEmployeeError("email", email)
