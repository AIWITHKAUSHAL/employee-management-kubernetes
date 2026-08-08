"""Seed data so Swagger has something to show on first run."""

from datetime import date

from app.core.logging_config import get_logger
from app.db.database import SessionLocal
from app.models.employee import Department, Employee, EmploymentStatus
from app.repositories.employee_repository import EmployeeRepository

logger = get_logger(__name__)

_NAMES = [
    ("Aarav Sharma", "Backend Engineer", Department.ENGINEERING, 950000),
    ("Diya Nair", "Frontend Engineer", Department.ENGINEERING, 880000),
    ("Kabir Mehta", "DevOps Engineer", Department.ENGINEERING, 1120000),
    ("Asha Iyer", "Data Engineer", Department.ENGINEERING, 1050000),
    ("Ravi Kulkarni", "QA Engineer", Department.ENGINEERING, 720000),
    ("Meena Rao", "HR Business Partner", Department.HR, 640000),
    ("Dev Patel", "Recruiter", Department.HR, 520000),
    ("Ishita Bose", "Sales Executive", Department.SALES, 600000),
    ("Rohan Gill", "Regional Sales Manager", Department.SALES, 1350000),
    ("Neha Verma", "Account Manager", Department.SALES, 780000),
    ("Arjun Menon", "Financial Analyst", Department.FINANCE, 890000),
    ("Sara Khan", "Accounts Payable Lead", Department.FINANCE, 700000),
    ("Vikram Singh", "Controller", Department.FINANCE, 1600000),
    ("Priya Deshmukh", "Content Strategist", Department.MARKETING, 660000),
    ("Aditya Jain", "Performance Marketer", Department.MARKETING, 810000),
    ("Tanvi Reddy", "Brand Manager", Department.MARKETING, 990000),
    ("Manish Gupta", "Operations Analyst", Department.OPERATIONS, 590000),
    ("Sneha Pillai", "Supply Chain Lead", Department.OPERATIONS, 1150000),
    ("Farhan Ali", "Support Engineer", Department.SUPPORT, 480000),
    ("Ananya Ghosh", "Support Team Lead", Department.SUPPORT, 760000),
    ("Karan Malhotra", "Site Reliability Engineer", Department.ENGINEERING, 1400000),
    ("Ritu Chawla", "Product Designer", Department.ENGINEERING, 970000),
    ("Nikhil Joshi", "Solutions Architect", Department.ENGINEERING, 1850000),
    ("Pooja Bhat", "Payroll Specialist", Department.HR, 550000),
    ("Suresh Kumar", "Inside Sales Rep", Department.SALES, 460000),
]

_STATUSES = [
    EmploymentStatus.ACTIVE,
    EmploymentStatus.ACTIVE,
    EmploymentStatus.ACTIVE,
    EmploymentStatus.PROBATION,
    EmploymentStatus.ON_LEAVE,
]


def seed_employees(force: bool = False) -> int:
    """Insert demo rows if the table is empty. Returns the number inserted."""
    session = SessionLocal()
    try:
        repo = EmployeeRepository(session)
        if repo.count() and not force:
            logger.info("Seed skipped - employees table is not empty")
            return 0

        rows = [
            Employee(
                employee_code=f"EMP-{1001 + index}",
                full_name=name,
                email=name.lower().replace(" ", ".") + "@example.com",
                phone=f"+9198{76500000 + index}",
                department=department.value,
                designation=designation,
                salary=float(salary),
                status=_STATUSES[index % len(_STATUSES)].value,
                date_of_joining=date(2019 + index % 6, 1 + index % 12, 1 + index % 28),
            )
            for index, (name, designation, department, salary) in enumerate(_NAMES)
        ]
        repo.bulk_create(rows)
        logger.info("Seeded %d employees", len(rows))
        return len(rows)
    finally:
        session.close()


def seed_admin_user() -> bool:
    """Create the bootstrap admin if no users exist yet. Returns True if created."""
    from app.core.config import settings
    from app.core.security import hash_password
    from app.models.user import Role, User
    from app.repositories.user_repository import UserRepository

    session = SessionLocal()
    try:
        repo = UserRepository(session)
        if repo.count():
            return False

        repo.create(
            User(
                email=settings.FIRST_ADMIN_EMAIL.lower(),
                full_name="System Administrator",
                hashed_password=hash_password(settings.FIRST_ADMIN_PASSWORD),
                role=Role.ADMIN.value,
                is_active=True,
            )
        )
        logger.warning(
            "Bootstrap admin created as %s - change this password immediately",
            settings.FIRST_ADMIN_EMAIL,
        )
        return True
    finally:
        session.close()
