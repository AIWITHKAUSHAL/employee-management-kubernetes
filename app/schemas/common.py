"""Reusable, generic response schemas."""

from math import ceil
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageMeta(BaseModel):
    page: int = Field(..., description="Current page number (1-based).", examples=[1])
    size: int = Field(..., description="Items requested per page.", examples=[10])
    total: int = Field(..., description="Total items matching the query.", examples=[42])
    total_pages: int = Field(..., description="Total number of pages.", examples=[5])
    has_next: bool = Field(..., description="True if another page follows.")
    has_prev: bool = Field(..., description="True if a previous page exists.")


class Page(BaseModel, Generic[T]):
    """Envelope returned by every list endpoint."""

    items: list[T] = Field(default_factory=list, description="Items on the current page.")
    meta: PageMeta

    @classmethod
    def create(cls, items: list[T], total: int, page: int, size: int) -> "Page[T]":
        total_pages = ceil(total / size) if size else 0
        return cls(
            items=items,
            meta=PageMeta(
                page=page,
                size=size,
                total=total,
                total_pages=total_pages,
                has_next=page < total_pages,
                has_prev=page > 1,
            ),
        )


class ErrorDetail(BaseModel):
    code: str = Field(..., examples=["employee_not_found"])
    message: str = Field(..., examples=["Employee with id '99' was not found."])
    details: object | None = Field(default=None, description="Field-level or contextual details.")


class ErrorResponse(BaseModel):
    """The single error shape used by every failure path in this API."""

    success: bool = False
    error: ErrorDetail
    request_id: str = Field(..., examples=["3f1c9d1a-7b2e-4a5f-9d0e-3b8c1f2a4d6e"])
    path: str | None = Field(default=None, examples=["/api/v1/employees/99"])


class MessageResponse(BaseModel):
    success: bool = True
    message: str


class HealthResponse(BaseModel):
    status: str = Field(..., examples=["ok"])
    service: str
    version: str
    environment: str
    database: str = Field(..., examples=["reachable"])
