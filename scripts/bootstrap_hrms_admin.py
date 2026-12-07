import argparse
from getpass import getpass

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.accounts import Permission, Role, RolePermission, User


ADMIN_PERMISSIONS = (
    "system.identity.view",
    "system.identity.manage",
    "hrms.leave.view",
    "hrms.leave.view_all",
    "hrms.leave.create",
    "hrms.leave.approve",
    "hrms.leave.reject",
    "hrms.leave.cancel",
    "inventory.view",
    "inventory.manage",
    "inventory.approve",
    "inventory.access.manage",
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create the first HRMS administrator after applying database migrations."
    )
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", required=True)
    args = parser.parse_args()

    password = getpass("Password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12:
        parser.error("Password must contain at least 12 characters.")
    if password != confirmation:
        parser.error("Passwords do not match.")

    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.username == args.username)) is not None:
            parser.error(f"User '{args.username}' already exists; refusing to alter it.")
        if db.scalar(select(User.id).where(User.email == args.email)) is not None:
            parser.error(f"Email '{args.email}' is already in use.")

        try:
            role = db.scalar(select(Role).where(Role.name == "system_admin"))
            if role is None:
                role = Role(
                    name="system_admin",
                    description="Initial system administrator; manage with RBAC.",
                )
                db.add(role)
                db.flush()
            user = User(
                role_id=role.id,
                username=args.username,
                email=args.email,
                full_name=args.full_name,
                password_hash=hash_password(password),
                is_active=True,
            )
            db.add(user)
            for code in ADMIN_PERMISSIONS:
                permission = db.scalar(
                    select(Permission).where(Permission.code == code)
                )
                if permission is None:
                    raise RuntimeError(
                        f"Permission '{code}' is missing; apply the HRMS RBAC migrations."
                    )
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
            db.commit()
        except Exception:
            db.rollback()
            raise
    print("System administrator created. Store the credentials securely.")


if __name__ == "__main__":
    main()
