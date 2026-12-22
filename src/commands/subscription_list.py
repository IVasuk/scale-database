"""List logical-replication subscriptions in local SCALE databases."""

import argparse
import sys

from dataclasses import dataclass

from psycopg2 import ProgrammingError
from psycopg2.extensions import parse_dsn
from scale_dbms.schema.schema_manager import deterministic_subscription_name

if __package__:
    from ._common import (
        DatabaseRecord,
        DatabaseSettings,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
    )
else:
    from _common import (
        DatabaseRecord,
        DatabaseSettings,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
    )


SUPPORTED_TYPES = {"server", "registrator"}


@dataclass(frozen=True)
class SubscriptionRecord:
    database_name: str
    database_type: str
    name: str
    publications: tuple[str, ...]
    enabled: bool
    slot_name: str | None
    publisher_endpoint: str
    publisher_host: str
    publisher_port: int
    publisher_database: str


@dataclass(frozen=True)
class ReplicationSlotRecord:
    name: str
    database_name: str
    plugin: str
    slot_type: str
    temporary: bool
    active: bool
    active_pid: int | None
    subscriber: str


def sort_subscriptions(
    subscriptions: list[SubscriptionRecord],
) -> list[SubscriptionRecord]:
    return sort_subscriptions(subscriptions)


def sort_replication_slots(
    slots: list[ReplicationSlotRecord],
) -> list[ReplicationSlotRecord]:
    return sorted(
        slots,
        key=lambda slot: (
            slot.subscriber == "невідомо",
            slot.subscriber.casefold(),
            slot.name.casefold(),
        ),
    )


def _publisher_parameters(subscription_name: str, connection_info: str) -> dict:
    try:
        return parse_dsn(connection_info)
    except ProgrammingError as error:
        raise ValueError(
            f"Некоректні параметри видавця для підписки {subscription_name!r}"
        ) from error


def _publisher_endpoint(parameters: dict) -> str:
    host = parameters.get("host") or parameters.get("hostaddr") or "локальний сокет"
    port = parameters.get("port") or "5432"
    database = parameters.get("dbname") or "—"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}/{database}"


def list_subscriptions(
    database: DatabaseRecord,
    settings: DatabaseSettings | None = None,
) -> list[SubscriptionRecord]:
    """Return subscriptions from one local SCALE database."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    if (
        database.scaledb_type is None
        or database.scaledb_type not in SUPPORTED_TYPES
    ):
        raise ValueError(
            f"База {database.name!r} не має підтримуваного типу SCALE"
        )
    database_type = database.scaledb_type
    settings = settings or load_settings()
    connection = connect_database(database.name, settings=settings)
    try:
        cursor = connection.execute_sql(
            """
            SELECT subname, subpublications, subenabled, subslotname, subconninfo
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
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()

    subscriptions = []
    for name, publications, enabled, slot_name, connection_info in rows:
        parameters = _publisher_parameters(name, connection_info)
        host = parameters.get("host") or parameters.get("hostaddr") or "localhost"
        subscriptions.append(
            SubscriptionRecord(
                database_name=database.name,
                database_type=database_type,
                name=name,
                publications=tuple(publications),
                enabled=enabled,
                slot_name=slot_name,
                publisher_endpoint=_publisher_endpoint(parameters),
                publisher_host=canonical_replication_address(host),
                publisher_port=int(parameters.get("port") or 5432),
                publisher_database=parameters.get("dbname") or "",
            )
        )
    return sorted(
        subscriptions,
        key=lambda subscription: (
            subscription.publisher_endpoint.casefold(),
            subscription.name.casefold(),
        ),
    )


def list_replication_slots(
    database: DatabaseRecord,
    settings: DatabaseSettings | None = None,
) -> list[ReplicationSlotRecord]:
    """Return logical replication slots belonging to one selected database."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    if (
        database.scaledb_type is None
        or database.scaledb_type not in SUPPORTED_TYPES
    ):
        raise ValueError(
            f"База {database.name!r} не має підтримуваного типу SCALE"
        )
    settings = settings or load_settings()
    connection = connect_database(database.name, settings=settings)
    try:
        cursor = connection.execute_sql(
            """
            SELECT slot_name, database, plugin, slot_type, temporary,
                   active, active_pid
            FROM pg_replication_slots
            WHERE database = current_database()
            ORDER BY slot_name
            """
        )
        try:
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()

    subscriptions = list_subscriptions(database, settings=settings)
    subscriber_by_slot = {}
    reciprocal_publications = (
        ("sc_status", "sc_calculations", "sc_photos")
        if database.scaledb_type == "registrator"
        else ("sc_calculations_delete", "sc_photos_delete")
    )
    for subscription in subscriptions:
        for publication in reciprocal_publications:
            reverse_slot = deterministic_subscription_name(
                publication,
                settings.replication_address,
                settings.port,
                database.name,
                subscription.publisher_host,
                subscription.publisher_port,
                subscription.publisher_database,
            )
            subscriber_by_slot.setdefault(
                reverse_slot,
                subscription.publisher_endpoint,
            )

    records = []
    for slot_name, slot_database, plugin, slot_type, temporary, active, active_pid in rows:
        subscriber_endpoint = subscriber_by_slot.get(slot_name)
        subscriber = (
            subscriber_endpoint or "невідомо"
        )
        records.append(
            ReplicationSlotRecord(
                name=slot_name,
                database_name=slot_database,
                plugin=plugin,
                slot_type=slot_type,
                temporary=temporary,
                active=active,
                active_pid=active_pid,
                subscriber=subscriber,
            )
        )
    return sort_replication_slots(records)


def print_subscriptions(subscriptions: list[SubscriptionRecord]) -> None:
    """Print subscription metadata in a table without connection strings."""
    headers = (
        "Видавець (адреса:порт/БД)",
        "Назва підписки",
        "Стан",
        "Слот реплікації",
    )
    rows = []
    for subscription in subscriptions:
        status = "увімкнена" if subscription.enabled else "вимкнена"
        slot_name = subscription.slot_name or "—"
        rows.append(
            (
                subscription.publisher_endpoint,
                subscription.name,
                status,
                slot_name,
            )
        )

    widths = [
        max([len(header), *(len(row[index]) for row in rows)])
        for index, header in enumerate(headers)
    ]
    header = f"{'№':>3}  " + "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    )
    print(header)
    print("-" * (5 + sum(widths) + 2 * (len(widths) - 1)))
    for index, row in enumerate(rows, start=1):
        print(
            f"{index:>3}  "
            + "  ".join(
                value.ljust(widths[column])
                for column, value in enumerate(row)
            )
        )


def print_replication_slots(slots: list[ReplicationSlotRecord]) -> None:
    """Print all replication slots in the selected database."""
    headers = (
        "Підписник (адреса:порт/БД)",
        "Назва слота",
        "Plugin",
        "Тип",
        "Стан",
        "Активний PID",
        "Тимчасовий",
    )
    rows = [
        (
            slot.subscriber,
            slot.name,
            slot.plugin,
            slot.slot_type,
            "активний" if slot.active else "неактивний",
            str(slot.active_pid) if slot.active_pid is not None else "—",
            "так" if slot.temporary else "ні",
        )
        for slot in slots
    ]
    widths = [
        max([len(header), *(len(row[index]) for row in rows)])
        for index, header in enumerate(headers)
    ]
    header = f"{'№':>3}  " + "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    )
    print(header)
    print("-" * (5 + sum(widths) + 2 * (len(widths) - 1)))
    for index, row in enumerate(rows, start=1):
        print(
            f"{index:>3}  "
            + "  ".join(
                value.ljust(widths[column])
                for column, value in enumerate(row)
            )
        )


def _select_local_database() -> DatabaseRecord | None:
    databases = [
        record
        for record in list_databases()
        if record.scaledb_type in SUPPORTED_TYPES
    ]
    if not databases:
        print("Баз даних типу server або registrator не знайдено.")
        return None

    print("Оберіть локальну базу даних, підписки якої потрібно переглянути:")
    print_database_table(databases)
    print("0. Скасувати")

    choice = input("Ваш вибір: ").strip()
    if choice == "0":
        return None
    if not choice.isdigit() or not 1 <= int(choice) <= len(databases):
        raise ValueError("Невірний вибір бази даних")
    return databases[int(choice) - 1]


def main(argv=None) -> int:
    if not require_admin():
        return 1
    try:
        parser = argparse.ArgumentParser(
            prog="scale-subscription-list",
            description="Показати підписки та replication slots бази",
        )
        parser.add_argument("--database")
        args = parser.parse_args(argv or [])
        if args.database:
            databases = {
                item.name: item
                for item in list_databases()
                if item.scaledb_type in SUPPORTED_TYPES
            }
            database = databases.get(args.database)
            if database is None:
                raise ValueError(
                    f"База {args.database!r} не знайдена або не має типу SCALE"
                )
        else:
            database = _select_local_database()
            if database is None:
                print("Перегляд підписок скасовано.")
                return 0
        settings = load_settings()
        subscriptions = list_subscriptions(database, settings=settings)
        slots = list_replication_slots(database, settings=settings)
    except Exception as error:
        print(f"Помилка отримання списку підписок: {error}")
        return 1

    print(f"\nБаза даних: {database.name} ({database.scaledb_type})")
    print("\nПідписки:")
    if subscriptions:
        print_subscriptions(subscriptions)
    else:
        print("Підписок у цій базі даних не знайдено.")

    print("\nReplication slots:")
    if slots:
        print_replication_slots(slots)
    else:
        print("Replication slots у цій базі даних не знайдено.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)
