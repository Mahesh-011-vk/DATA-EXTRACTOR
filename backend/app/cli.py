from __future__ import annotations

import argparse
import getpass
import os
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models.auth import Department, Organization, RoleName, User
from app.services.auth_service import get_role_by_name


def _read_password(args: argparse.Namespace) -> str:
    if args.password_stdin:
        line = sys.stdin.readline().rstrip("\r\n")
        if not line:
            raise ValueError("Expected password on stdin when --password-stdin is set.")
        return line
    if args.password_env and os.getenv(args.password_env):
        return os.environ[args.password_env]
    return getpass.getpass("Initial admin password (min 12 chars): ")


def bootstrap_admin(args: argparse.Namespace) -> int:
    settings = get_settings()
    password = _read_password(args)

    session_factory = get_session_factory(settings)
    with session_factory() as db:
        org = db.scalars(select(Organization).where(Organization.slug == args.org_slug)).first()
        if org is None:
            org = Organization(name=args.org_name, slug=args.org_slug)
            db.add(org)
            db.flush()

        dept = db.scalars(
            select(Department).where(Department.org_id == org.id, Department.code == args.dept_code.upper())
        ).first()
        if dept is None:
            dept = Department(org_id=org.id, name=args.dept_name, code=args.dept_code.upper())
            db.add(dept)
            db.flush()

        email = args.email.strip().lower()
        existing = db.scalars(select(User).where(User.email == email)).first()
        if existing is not None:
            print(f"Admin user {email} already exists (org={org.slug}).")
            return 0

        role = get_role_by_name(db, RoleName.SYSTEM_ADMIN.value)
        user = User(
            org_id=org.id,
            department_id=dept.id,
            role_id=role.id,
            email=email,
            full_name=args.full_name,
            password_hash=hash_password(password, min_length=settings.min_password_length),
        )
        db.add(user)
        db.commit()
        print(f"Bootstrapped organization '{org.slug}', department '{dept.code}', system_admin '{email}'.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Data Extractor Enterprise CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    boot = sub.add_parser("bootstrap-admin", help="Create initial organization, department, and system_admin")
    boot.add_argument("--org-name", default="Enterprise Org")
    boot.add_argument("--org-slug", default="enterprise")
    boot.add_argument("--dept-name", default="Platform Administration")
    boot.add_argument("--dept-code", default="ADMIN")
    boot.add_argument("--email", required=True)
    boot.add_argument("--full-name", default="System Administrator")
    boot.add_argument("--password-env", default=None, help="Optional env var name if explicitly passed via docker compose exec -e")
    boot.add_argument("--password-stdin", action="store_true", help="Read initial password from stdin (recommended for automation)")

    parsed = parser.parse_args()
    if parsed.command == "bootstrap-admin":
        return bootstrap_admin(parsed)
    return 1


if __name__ == "__main__":
    sys.exit(main())
