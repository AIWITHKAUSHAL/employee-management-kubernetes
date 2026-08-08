"""Data-access layer.

Only this module knows SQLAlchemy. Swapping SQLite for Postgres, or the ORM for
raw SQL, is a change contained entirely inside this file.
"""

from datetime import date
from typing import Any

from sqlalchemy import Select, asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.employee import Employee

# Whitelist: protects the ORDER BY clause from arbitrary user input.
SORTABLE_FIELDS: dict[str, Any] = {
    "id": Employee.id,
    "employee_code": Employee.employee_code,
    "full_name": Employee.full_name,
    "email": Employee.email,
    "department": Employee.department,
    "designation": Employee.designation,
    "salary": Employee.salary,
    "status": Employee.status,
    "date_of_joining": Employee.date_of_joining,
    "created_at": Employee.created_at,
}


class EmployeeRepository:
    """CRUD + query building for the `employees` table."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ reads
    def get_by_id(self, employee_id: int) -> Employee | None:
        return self.session.get(Employee, employee_id)

    def get_by_email(self, email: str) -> Employee | None:
        stmt = select(Employee).where(func.lower(Employee.email) == email.lower())
        return self.session.scalars(stmt).first()

    def get_by_code(self, code: str) -> Employee | None:
        stmt = select(Employee).where(Employee.employee_code == code.upper())
        return self.session.scalars(stmt).first()

    def _base_query(
        self,
        search: str | None = None,
        department: str | None = None,
        status: str | None = None,
        designation: str | None = None,
        min_salary: float | None = None,
        max_salary: float | None = None,
        joined_after: date | None = None,
        joined_before: date | None = None,
    ) -> Select[tuple[Employee]]:
        stmt = select(Employee)

        # --- Search: case-insensitive partial match across the useful columns
        if search:
            pattern = f"%{search.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Employee.full_name).like(pattern),
                    func.lower(Employee.email).like(pattern),
                    func.lower(Employee.designation).like(pattern),
                    func.lower(Employee.employee_code).like(pattern),
                )
            )

        # --- Filters: each one is additive (AND)
        if department:
            stmt = stmt.where(Employee.department == department)
        if status:
            stmt = stmt.where(Employee.status == status)
        if designation:
            stmt = stmt.where(func.lower(Employee.designation).like(f"%{designation.lower()}%"))
        if min_salary is not None:
            stmt = stmt.where(Employee.salary >= min_salary)
        if max_salary is not None:
            stmt = stmt.where(Employee.salary <= max_salary)
        if joined_after:
            stmt = stmt.where(Employee.date_of_joining >= joined_after)
        if joined_before:
            stmt = stmt.where(Employee.date_of_joining <= joined_before)

        return stmt

    def list_paginated(
        self,
        *,
        page: int,
        size: int,
        sort_by: str = "id",
        sort_order: str = "asc",
        **filters: Any,
    ) -> tuple[list[Employee], int]:
        """Return (rows for this page, total rows matching the filters)."""
        stmt = self._base_query(**filters)

        # COUNT runs against the same filters but without ORDER BY / LIMIT.
        total = self.session.scalar(
            select(func.count()).select_from(stmt.subquery())
        ) or 0

        column = SORTABLE_FIELDS[sort_by]
        stmt = stmt.order_by(desc(column) if sort_order == "desc" else asc(column))
        stmt = stmt.offset((page - 1) * size).limit(size)

        return list(self.session.scalars(stmt).all()), total

    def department_stats(self) -> list[tuple[str, int, float]]:
        stmt = (
            select(
                Employee.department,
                func.count(Employee.id),
                func.coalesce(func.avg(Employee.salary), 0.0),
            )
            .group_by(Employee.department)
            .order_by(Employee.department)
        )
        return [(row[0], row[1], float(row[2])) for row in self.session.execute(stmt).all()]

    def count(self) -> int:
        return self.session.scalar(select(func.count()).select_from(Employee)) or 0

    # ----------------------------------------------------------------- writes
    def create(self, employee: Employee) -> Employee:
        self.session.add(employee)
        self.session.commit()
        self.session.refresh(employee)
        return employee

    def update(self, employee: Employee, data: dict[str, Any]) -> Employee:
        for field, value in data.items():
            setattr(employee, field, value)
        self.session.commit()
        self.session.refresh(employee)
        return employee

    def delete(self, employee: Employee) -> None:
        self.session.delete(employee)
        self.session.commit()

    def bulk_create(self, employees: list[Employee]) -> None:
        self.session.add_all(employees)
        self.session.commit()
