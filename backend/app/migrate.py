"""Create the tables in the configured database: `python -m app.migrate`."""

from app import database
from config import settings


def main() -> None:
    database.backend().apply_schema()
    print(f"Schema applied to the {settings.DB_BACKEND} database.")


if __name__ == "__main__":
    main()
