"""ORM model + domain enums for Employee."""

from datetime import date, datetime
from enum import Enum

from sqlalchemy import Date, DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class Department(str, Enum):
    ENGINEERING = "Engineering"
    HR = "HR"
    SALES = "Sales"
    FINANCE = "Finance"
    MARKETING = "Marketing"
    OPERATIONS = "Operations"
    SUPPORT = "Support"


class EmploymentStatus(str, Enum):
    ACTIVE = "Active"
    PROBATION = "Probation"
    ON_LEAVE = "On Leave"
    RESIGNED = "Resigned"


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    employee_code: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    department: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    designation: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    salary: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=EmploymentStatus.ACTIVE.value, index=True, nullable=False
    )
    date_of_joining: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    manager_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Employee id={self.id} code={self.employee_code} name={self.full_name!r}>"
