"""Pydantic v2 schemas - the request/response contract of the API."""

import re
from datetime import date, datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.models.employee import Department, EmploymentStatus

PHONE_RE = re.compile(r"^\+?[0-9\s\-]{7,15}$")
CODE_RE = re.compile(r"^EMP-\d{4,6}$")
NAME_RE = re.compile(r"[A-Za-z][A-Za-z.\-'\s]*")


# --- Shared validation helpers (reused by create / replace / update schemas) ---
def clean_name(value: str) -> str:
    if not NAME_RE.fullmatch(value):
        raise ValueError("full_name may only contain letters, spaces, apostrophes and hyphens")
    return " ".join(value.split()).title()


def clean_phone(value: str | None) -> str | None:
    if value is None:
        return None
    if not PHONE_RE.fullmatch(value):
        raise ValueError("phone must be 7-15 digits, optionally prefixed with '+'")
    return value


def clean_joining_date(value: date) -> date:
    if value > date.today():
        raise ValueError("date_of_joining cannot be in the future")
    if value.year < 1970:
        raise ValueError("date_of_joining is unrealistically old")
    return value


def clean_code(value: str) -> str:
    value = value.upper().strip()
    if not CODE_RE.fullmatch(value):
        raise ValueError("employee_code must look like EMP-1001 (4 to 6 digits)")
    return value

# Reusable annotated types keep the constraints in one place and make them
# show up in the generated OpenAPI schema.
FullName = Annotated[str, Field(min_length=2, max_length=120, examples=["Aarav Sharma"])]
Designation = Annotated[str, Field(min_length=2, max_length=100, examples=["Backend Engineer"])]
Salary = Annotated[float, Field(gt=0, le=100_000_000, examples=[950000.0])]


class EmployeeBase(BaseModel):
    """Fields shared by create and read."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    full_name: FullName = Field(..., description="Employee's full legal name.")
    email: EmailStr = Field(..., description="Unique work email address.")
    phone: str | None = Field(
        default=None, description="Optional contact number.", examples=["+91 9876543210"]
    )
    department: Department = Field(..., description="Department the employee belongs to.")
    designation: Designation = Field(..., description="Job title.")
    salary: Salary = Field(..., description="Annual CTC in INR. Must be greater than zero.")
    status: EmploymentStatus = Field(
        default=EmploymentStatus.ACTIVE, description="Current employment status."
    )
    date_of_joining: date = Field(..., description="Joining date. Cannot be in the future.")
    manager_id: int | None = Field(
        default=None, gt=0, description="Id of the reporting manager, if any."
    )

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return clean_name(value)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        return clean_phone(value)

    @field_validator("date_of_joining")
    @classmethod
    def validate_joining_date(cls, value: date) -> date:
        return clean_joining_date(value)

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str) -> str:
        return value.lower()


class EmployeeCreate(EmployeeBase):
    """Payload for POST /employees."""

    employee_code: str = Field(
        ...,
        description="Unique company code in the form EMP-0001.",
        examples=["EMP-1001"],
    )

    @field_validator("employee_code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return clean_code(value)

    model_config = ConfigDict(
        str_strip_whitespace=True,
        use_enum_values=True,
        json_schema_extra={
            "example": {
                "employee_code": "EMP-1001",
                "full_name": "Aarav Sharma",
                "email": "aarav.sharma@example.com",
                "phone": "+91 9876543210",
                "department": "Engineering",
                "designation": "Backend Engineer",
                "salary": 950000,
                "status": "Active",
                "date_of_joining": "2023-04-01",
                "manager_id": None,
            }
        },
    )


class EmployeeUpdate(BaseModel):
    """Payload for PATCH /employees/{id} - every field optional."""

    model_config = ConfigDict(str_strip_whitespace=True, use_enum_values=True)

    full_name: FullName | None = None
    email: EmailStr | None = None
    phone: str | None = None
    department: Department | None = None
    designation: Designation | None = None
    salary: Salary | None = None
    status: EmploymentStatus | None = None
    date_of_joining: date | None = None
    manager_id: int | None = Field(default=None, gt=0)

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        return clean_name(value) if value is not None else None

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        return clean_phone(value)

    @field_validator("date_of_joining")
    @classmethod
    def validate_joining_date(cls, value: date | None) -> date | None:
        return clean_joining_date(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str | None) -> str | None:
        return value.lower() if value else value

    @model_validator(mode="after")
    def at_least_one_field(self) -> "EmployeeUpdate":
        if not self.model_dump(exclude_unset=True):
            raise ValueError("provide at least one field to update")
        return self


class EmployeeReplace(EmployeeBase):
    """Payload for PUT /employees/{id} - full replacement, code is immutable."""


class EmployeeRead(EmployeeBase):
    """What the API returns. `from_attributes` lets it read straight off the ORM row."""

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)

    id: int
    employee_code: str
    created_at: datetime
    updated_at: datetime


class DepartmentStat(BaseModel):
    department: str
    employee_count: int
    average_salary: float


class EmployeeStats(BaseModel):
    total_employees: int
    by_department: list[DepartmentStat]
