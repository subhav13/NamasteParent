"""Create an account, or set a new password for one: `python -m app.accounts you@example.com`.

Works with sign-up closed. A new password signs out every browser using the old one.
"""

import argparse
import getpass
import sys

from app import database
from app.schemas import normalize_email
from app.security import passwords
from app.services import auth_service


def set_password(email: str, password: str) -> str:
    """Returns "created" or "updated". Raises ValueError for an unusable email or password."""
    email = normalize_email(email)
    if not passwords.MIN_LENGTH <= len(password) <= passwords.MAX_LENGTH:
        raise ValueError(
            f"The password needs {passwords.MIN_LENGTH} to {passwords.MAX_LENGTH} characters."
        )
    password_hash = passwords.hash_password_sync(password)
    found = database.table("users").select("id").eq("email", email).execute().data
    if not found:
        auth_service.create_account(email, password_hash)
        return "created"
    user_id = found[0]["id"]
    current = database.table("user_credentials").select("token_version").eq("user_id", user_id)
    rows = current.execute().data
    database.table("user_credentials").upsert(
        {
            "user_id": user_id,
            "password_hash": password_hash,
            "token_version": rows[0]["token_version"] + 1 if rows else 0,
        },
        on_conflict="user_id",
    ).execute()
    return "updated"


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an account or set its password.")
    parser.add_argument("email")
    email = parser.parse_args().email
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("Type it again: "):
        sys.exit("The two passwords differ.")
    try:
        database.prepare()
        print(f"Account {set_password(email, password)}.")
    except ValueError as e:
        sys.exit(str(e))
    except database.DatabaseError as e:
        sys.exit(f"The database could not be used (code {e.code}). Run `python -m app.migrate`.")


if __name__ == "__main__":
    main()
