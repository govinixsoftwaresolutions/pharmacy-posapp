import argparse

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.accounts import Permission, Role, RolePermission


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Grant existing permissions to an existing role."
    )
    parser.add_argument("--role", required=True, help="Exact existing role name.")
    parser.add_argument(
        "--permission",
        required=True,
        action="append",
        dest="permissions",
        help="Permission code; repeat this option to grant multiple permissions.",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        role = db.scalar(select(Role).where(Role.name == args.role))
        if role is None:
            parser.error(f"Role '{args.role}' does not exist.")

        permission_rows = db.scalars(
            select(Permission).where(Permission.code.in_(set(args.permissions)))
        ).all()
        found_codes = {permission.code for permission in permission_rows}
        missing_codes = set(args.permissions) - found_codes
        if missing_codes:
            parser.error(f"Unknown permission code(s): {', '.join(sorted(missing_codes))}")

        for permission in permission_rows:
            existing = db.get(RolePermission, (role.id, permission.id))
            if existing is None:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        db.commit()
        print(f"Granted {len(permission_rows)} permission(s) to role '{role.name}'.")


if __name__ == "__main__":
    main()
