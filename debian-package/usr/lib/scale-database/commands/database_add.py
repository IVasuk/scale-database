"""Create a SCALE database and initialize its schema."""

import re
import subprocess
import argparse
import sys

from scale_dbms.schema.schema_manager import SchemaManager

if __package__:
    from ._common import (
        DatabaseSettings,
        connect_admin,
        connect_database,
        load_settings,
        quote_identifier,
        quote_literal,
        require_admin,
    )
else:
    from _common import (
        DatabaseSettings,
        connect_admin,
        connect_database,
        load_settings,
        quote_identifier,
        quote_literal,
        require_admin,
    )


DATABASE_TYPES = ("server", "registrator")
DATABASE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
ENCODING_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _normalized_locale(value: str) -> str:
    return re.sub(r"[._-]", "", value).casefold()


def _validate_locale_available(locale_name: str) -> None:
    result = subprocess.run(
        ["locale", "-a"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    available = {_normalized_locale(item.strip()) for item in result.stdout.splitlines()}
    if _normalized_locale(locale_name) not in available:
        raise ValueError(
            f"Системна locale {locale_name!r} недоступна PostgreSQL. "
            "Виберіть locale з `locale -a`; команда її не генерує."
        )


def validate_database_parameters(
    name: str,
    database_type: str,
    settings: DatabaseSettings | None = None,
) -> None:
    """Validate database parameters loaded from package settings."""
    if not DATABASE_NAME_PATTERN.fullmatch(name):
        raise ValueError(
            "Назва бази має починатися з літери або '_' та містити лише "
            "латинські літери, цифри й '_'; максимум 63 символи."
        )
    if database_type not in DATABASE_TYPES:
        raise ValueError(f"Невідомий тип бази даних: {database_type}")
    settings = settings or load_settings()
    encoding = settings.default_encoding
    locale_name = settings.default_locale
    timezone = settings.default_timezone
    if not ENCODING_PATTERN.fullmatch(encoding):
        raise ValueError(f"Некоректна назва кодування: {encoding}")
    if not locale_name.strip():
        raise ValueError("Locale не може бути порожньою")
    if not timezone.strip():
        raise ValueError("Часовий пояс не може бути порожнім")
    _validate_locale_available(locale_name)
    admin_connection = connect_admin(settings=settings)
    try:
        cursor = admin_connection.execute_sql(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (name,),
        )
        try:
            if cursor.fetchone():
                raise ValueError(f"База даних {name!r} вже існує")
        finally:
            cursor.close()

        cursor = admin_connection.execute_sql(
            "SELECT 1 FROM pg_timezone_names WHERE name = %s",
            (timezone,),
        )
        try:
            if cursor.fetchone() is None:
                raise ValueError(f"Невідомий часовий пояс PostgreSQL: {timezone}")
        finally:
            cursor.close()

        cursor = admin_connection.execute_sql(
            "SELECT pg_char_to_encoding(%s)",
            (encoding,),
        )
        try:
            if cursor.fetchone()[0] == -1:
                raise ValueError(f"PostgreSQL не підтримує кодування {encoding}")
        finally:
            cursor.close()
    finally:
        admin_connection.close()


def database_add(
    name: str,
    database_type: str,
    settings: DatabaseSettings | None = None,
) -> None:
    """Create and initialize a database using package defaults."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    settings = settings or load_settings()
    validate_database_parameters(name, database_type, settings)
    encoding = settings.default_encoding
    locale_name = settings.default_locale
    timezone = settings.default_timezone
    admin_connection = connect_admin(settings=settings)
    created = False
    schema_database = None
    try:
        admin_connection.execute_sql(
            f"CREATE DATABASE {quote_identifier(name)} "
            f"WITH OWNER {quote_identifier(settings.admin_user)} "
            f"ENCODING {quote_literal(encoding)} "
            f"LOCALE {quote_literal(locale_name)} TEMPLATE template0"
        )
        created = True

        admin_connection.execute_sql(
            f"ALTER DATABASE {quote_identifier(name)} "
            f"SET timezone TO {quote_literal(timezone)}"
        )

        schema_database = connect_database(name, settings=settings)
        schema_manager = SchemaManager(schema_database)
        schema_manager.create_scaledb_type(database_type)
        schema_manager.create_scaledb_id()
        schema_manager.create_tables()
        schema_manager.create_publications("all")
    except Exception as error:
        if created:
            if schema_database is not None and not schema_database.is_closed():
                schema_database.close()
            try:
                admin_connection.execute_sql(
                    f"DROP DATABASE {quote_identifier(name)}"
                )
            except Exception as cleanup_error:
                raise RuntimeError(
                    f"Не вдалося ініціалізувати базу {name!r} ({error}); "
                    f"також не вдалося видалити частково створену базу ({cleanup_error})"
                ) from error
        raise
    finally:
        if schema_database is not None and not schema_database.is_closed():
            schema_database.close()
        admin_connection.close()


def _prompt_value(label: str, default: str | None = None) -> str:
    while True:
        suffix = f" [{default}]" if default is not None else ""
        value = input(f"{label}{suffix}: ").strip()
        value = value or (default or "")
        if value:
            return value
        print("Значення не може бути порожнім.")


def main(argv=None) -> int:
    if not require_admin():
        return 1
    try:
        parser = argparse.ArgumentParser(
            prog="scale-database-add",
            description="Створити базу даних SCALE",
        )
        parser.add_argument("--name")
        parser.add_argument("--type", choices=DATABASE_TYPES)
        parser.add_argument("--yes", action="store_true")
        args = parser.parse_args(argv or [])
        settings = load_settings()

        package_mode = bool(args.name or args.type or args.yes)
        if args.yes and (not args.name or not args.type):
            raise ValueError(
                "Пакетний режим потребує --name і --type"
            )

        if args.name:
            name = args.name
        else:
            name = _prompt_value("Назва бази даних")

        if args.type:
            database_type = args.type
        else:
            print("Тип бази даних:")
            print("1. server")
            print("2. registrator")
            while True:
                choice = input("Оберіть тип [1/2]: ").strip()
                if choice in ("1", "2"):
                    database_type = DATABASE_TYPES[int(choice) - 1]
                    break
                print("Введіть 1 для server або 2 для registrator.")

        encoding = settings.default_encoding
        locale_name = settings.default_locale
        timezone = settings.default_timezone
        validate_database_parameters(name, database_type, settings)
        print(
            f"\nБаза: {name}\nТип: {database_type}\nКодування: {encoding}"
            f"\nLocale: {locale_name}\nЧасовий пояс: {timezone}"
            f"\nВласник: {settings.admin_user}"
        )
        if not args.yes:
            if input("Створити базу даних? [y/N]: ").strip().casefold() not in (
                "y",
                "yes",
                "т",
                "так",
            ):
                print("Створення скасовано.")
                return 0

        database_add(name, database_type, settings=settings)
    except (EOFError, KeyboardInterrupt):
        print("\nСтворення бази даних скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка створення бази даних: {error}")
        return 1

    print(f"Базу даних {name!r} типу {database_type!r} створено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
