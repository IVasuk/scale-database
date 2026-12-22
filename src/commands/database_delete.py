"""Delete an existing SCALE database after explicit confirmation."""

import argparse
import time
import sys

if __package__:
    from ._common import (
        connect_admin,
        connect_database,
        list_databases,
        print_database_table,
        quote_identifier,
        require_admin,
    )
else:
    from _common import (
        connect_admin,
        connect_database,
        list_databases,
        print_database_table,
        quote_identifier,
        require_admin,
    )

SCALE_DATABASE_TYPES = {"server", "registrator"}


class SubscriptionsExistError(RuntimeError):
    def __init__(
        self,
        database_name: str,
        subscription_names: list[str],
        managed_slot_names: list[str] | None = None,
    ):
        self.database_name = database_name
        self.subscription_names = subscription_names
        self.managed_slot_names = managed_slot_names or []
        details = []
        if subscription_names:
            details.append(
                "підписки: " + ", ".join(subscription_names)
            )
        if self.managed_slot_names:
            details.append(
                "реплікаційні слоти: " + ", ".join(self.managed_slot_names)
            )
        super().__init__(
            f"У базі даних {database_name!r} є підписки. "
            "Спочатку видаліть їх командою scale-subscription-delete: "
            + "; ".join(details)
        )


def terminate_database_sessions(connection, database_name: str) -> list[int]:
    """Terminate all remaining backend sessions using the target database."""
    if not database_name:
        raise ValueError("Не вказано назву бази даних")

    cursor = connection.execute_sql(
        """
        SELECT pid
        FROM pg_stat_activity
        WHERE datname = %s
          AND pid <> pg_backend_pid()
        ORDER BY pid
        """,
        (database_name,),
    )
    try:
        pids = [row[0] for row in cursor.fetchall()]
    finally:
        cursor.close()

    for pid in pids:
        terminate_cursor = connection.execute_sql(
            "SELECT pg_terminate_backend(%s)",
            (pid,),
        )
        terminate_cursor.close()

    deadline = time.monotonic() + 5
    while True:
        cursor = connection.execute_sql(
            """
            SELECT count(*)
            FROM pg_stat_activity
            WHERE datname = %s
              AND pid <> pg_backend_pid()
            """,
            (database_name,),
        )
        try:
            remaining = cursor.fetchone()[0]
        finally:
            cursor.close()
        if remaining == 0:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"База даних {database_name!r} ще використовує інші сесії "
                f"({remaining})"
            )
        time.sleep(0.1)
    return pids


def database_delete(name: str, confirm_orphaned_slots: bool = False) -> dict:
    """Drop a SCALE database only after its subscriptions are removed."""
    del confirm_orphaned_slots
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    if name in {"postgres", "template0", "template1"}:
        raise ValueError(f"Системну базу даних {name!r} видаляти не можна")

    record = next((item for item in list_databases() if item.name == name), None)
    if record is None:
        raise ValueError(f"База даних {name!r} не знайдена")
    if record.scaledb_type not in SCALE_DATABASE_TYPES:
        raise ValueError(
            f"База даних {name!r} не має відомої схеми SCALE; "
            "видалення заборонене."
        )

    target_connection = connect_database(name)
    try:
        cursor = target_connection.execute_sql(
            """
            SELECT subname
            FROM pg_subscription
            WHERE subdbid = (
                SELECT oid
                FROM pg_database
                WHERE datname = current_database()
            )
            ORDER BY subname
            """
        )
        try:
            subscription_names = [row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()
        cursor = target_connection.execute_sql(
            """
            SELECT slot_name
            FROM pg_replication_slots
            WHERE database = current_database()
              AND left(slot_name, 6) = 'scale_'
            ORDER BY slot_name
            """
        )
        try:
            managed_slot_names = [row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()
    finally:
        target_connection.close()
    if subscription_names or managed_slot_names:
        raise SubscriptionsExistError(
            name,
            subscription_names,
            managed_slot_names,
        )

    connection = connect_admin()
    try:
        terminate_database_sessions(connection, name)
        connection.execute_sql(
            f"DROP DATABASE {quote_identifier(name)}"
        )
    finally:
        connection.close()
    return {
        "deleted_database": name,
        "subscription_names": [],
        "managed_slot_names": [],
    }


def main(argv=None) -> int:
    if not require_admin():
        return 1
    try:
        parser = argparse.ArgumentParser(
            prog="scale-database-delete",
            description="Видалити базу даних SCALE",
        )
        parser.add_argument("--name")
        parser.add_argument("--yes", action="store_true")
        args = parser.parse_args(argv or [])
        if args.yes and not args.name:
            raise ValueError(
                "Пакетний режим потребує --name"
            )
        databases = [
            item for item in list_databases()
            if item.scaledb_type in SCALE_DATABASE_TYPES
        ]
        if not databases:
            print("Баз даних SCALE для видалення не знайдено.")
            return 0

        if args.name:
            selected = next(
                (item for item in databases if item.name == args.name),
                None,
            )
            if selected is None:
                raise ValueError(f"База даних {args.name!r} не знайдена")
        else:
            print("Бази даних SCALE:")
            print_database_table(databases)
            print("0. Скасувати")
            choice = input("Оберіть базу для видалення: ").strip()
            if choice == "0":
                print("Видалення скасовано.")
                return 0
            if not choice.isdigit() or not 1 <= int(choice) <= len(databases):
                print("Невірний вибір.")
                return 1
            selected = databases[int(choice) - 1]

        if args.yes:
            confirmation = selected.name
        else:
            confirmation = input(
                f"Для підтвердження введіть назву бази {selected.name!r}: "
            ).strip()
        if confirmation != selected.name:
            print("Назва не збігається. Видалення скасовано.")
            return 0

        try:
            database_delete(selected.name)
        except SubscriptionsExistError as error:
            print(f"Помилка видалення бази даних: {error}")
            should_cleanup = args.yes
            if not args.yes:
                should_cleanup = input(
                "Запустити scale-subscription-delete для видалення підписок? [y/N]: "
                ).strip().casefold() in ("y", "yes", "т", "так")
            if should_cleanup:
                if __package__:
                    from .subscription_delete import delete_subscriptions_for_database
                else:
                    from subscription_delete import delete_subscriptions_for_database
                try:
                    cleanup_report = delete_subscriptions_for_database(selected)
                    print(
                        "Підписки видалено для поточної бази "
                        f"{selected.name!r}."
                    )
                except Exception as cleanup_error:
                    print(
                        "Помилка видалення підписок для поточної бази "
                        f"{selected.name!r}: {cleanup_error}"
                    )
                    return 1

                try:
                    database_delete(selected.name)
                except SubscriptionsExistError as remaining_error:
                    print(
                        "Підписки або слоти ще залишилися; "
                        f"база не видалена: {remaining_error}"
                    )
                    return 1
                except Exception as drop_error:
                    print(f"Помилка видалення бази даних: {drop_error}")
                    return 1
                print(f"Базу даних {selected.name!r} видалено.")
                return 0

            print(
                "Підписки не видалено; база даних "
                f"{selected.name!r} залишена."
            )
            return 0
    except (EOFError, KeyboardInterrupt):
        print("\nВидалення скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка видалення бази даних: {error}")
        return 1

    print(f"Базу даних {selected.name!r} видалено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
