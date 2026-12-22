"""Delete a complete logical-replication subscription group."""

import argparse
import sys

from collections import defaultdict

from scale_dbms.schema.schema_manager import SchemaManager

if __package__:
    from ._common import (
        DatabaseSettings,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        remove_replication_peer_hba,
        require_admin,
    )
    from .subscription_list import SUPPORTED_TYPES, list_subscriptions
else:
    from _common import (
        DatabaseSettings,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        remove_replication_peer_hba,
        require_admin,
    )
    from subscription_list import SUPPORTED_TYPES, list_subscriptions


def _subscription_groups(subscriptions):
    groups = defaultdict(list)
    for subscription in subscriptions:
        key = (
            subscription.publisher_host,
            subscription.publisher_port,
            subscription.publisher_database,
        )
        groups[key].append(subscription)
    return sorted(groups.items())


def _select_publisher_group(subscriptions):
    groups = _subscription_groups(subscriptions)
    if not groups:
        print("У цій базі даних немає груп підписок для видалення.")
        return None

    print("Оберіть видавця, групу підписок до якого потрібно видалити:")
    print(f"{'№':>3}  {'Видавець (адреса:порт/БД)':<46} {'Підписок':>9}")
    print("-" * 64)
    for index, ((host, port, database), group) in enumerate(groups, start=1):
        endpoint = f"{host}:{port}/{database}"
        print(f"{index:>3}  {endpoint:<46.46} {len(group):>9}")
    print("0. Скасувати")

    choice = input("Ваш вибір: ").strip()
    if choice == "0":
        return None
    if not choice.isdigit() or not 1 <= int(choice) <= len(groups):
        raise ValueError("Невірний вибір видавця")
    return groups[int(choice) - 1]


def _has_subscriptions_to_host(connection, peer_host: str) -> bool:
    cursor = connection.execute_sql(
        """
        SELECT subconninfo
        FROM pg_subscription
        WHERE subdbid = (
            SELECT oid FROM pg_database WHERE datname = current_database()
        )
        """
    )
    try:
        conninfos = [row[0] for row in cursor.fetchall()]
    finally:
        cursor.close()

    from psycopg2.extensions import parse_dsn

    for conninfo in conninfos:
        parameters = parse_dsn(conninfo)
        host = parameters.get("host") or parameters.get("hostaddr")
        if host and canonical_replication_address(host) == peer_host:
            return True
    return False


def delete_subscription_group(
    local_database: str,
    publisher_host: str,
    publisher_port: int,
    publisher_database: str,
    settings: DatabaseSettings | None = None,
) -> dict:
    """Delete local subscriptions and reciprocal slots for one peer database."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    settings = settings or load_settings()
    local_address = settings.replication_address
    if not local_address:
        raise ValueError("Не налаштована адреса цього вузла для реплікації")
    local_address = canonical_replication_address(local_address)
    publisher_host = canonical_replication_address(publisher_host)

    records = {record.name: record for record in list_databases()}
    record = records.get(local_database)
    if record is None or record.scaledb_type not in SUPPORTED_TYPES:
        raise ValueError(
            f"База {local_database!r} не знайдена або не має типу SCALE"
        )

    connection = connect_database(local_database, settings=settings)
    try:
        manager = SchemaManager(connection)
        direct = manager.delete_subscriptions(
            variant="all",
            host=publisher_host,
            port=publisher_port,
            dbname=publisher_database,
            subscriber_host=local_address,
            subscriber_port=settings.port,
        )
        if direct["errors"]:
            details = "; ".join(
                f"{name}: {error}" for name, error in direct["errors"]
            )
            raise RuntimeError(
                f"Не всі локальні підписки вдалося видалити: {details}"
            )

        hba_removed = False
        hba_retained = False
        if _has_subscriptions_to_host(connection, publisher_host):
            hba_retained = True
            print(
                "HBA-правило залишено: у цій базі є інші підписки "
                f"до вузла {publisher_host}."
            )
        else:
            try:
                hba_removed = remove_replication_peer_hba(
                    publisher_host,
                    local_database,
                    settings.admin_user,
                )
            except ValueError as error:
                hba_retained = True
                print(f"Увага: {error}")

        reverse = manager.delete_reverse_slots(
            subscriber_host=publisher_host,
            subscriber_port=publisher_port,
            subscriber_dbname=publisher_database,
            publisher_host=local_address,
            publisher_port=settings.port,
        )
    finally:
        connection.close()

    if reverse["errors"]:
        details = "; ".join(
            f"{name}: {error}" for name, error in reverse["errors"]
        )
        raise RuntimeError(
            "Не всі слоти зворотньої реплікації вдалося видалити: " + details
        )
    return {
        "deleted": direct["deleted"],
        "remote_slots_deferred": direct["remote_slots_deferred"],
        "reverse_slots_removed": reverse["removed"],
        "hba_removed": hba_removed,
        "hba_retained": hba_retained,
    }


def delete_subscriptions_for_database(
    local_database,
    settings: DatabaseSettings | None = None,
) -> dict:
    """Delete every subscription group for one explicitly selected database."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    if isinstance(local_database, str):
        database_name = local_database
    else:
        database_name = getattr(local_database, "name", "")
    if not database_name:
        raise ValueError("Не вказано назву локальної бази даних")

    settings = settings or load_settings()
    records = {record.name: record for record in list_databases()}
    record = records.get(database_name)
    if record is None or record.scaledb_type not in SUPPORTED_TYPES:
        raise ValueError(
            f"База {database_name!r} не знайдена або не має типу SCALE"
        )

    subscriptions = list_subscriptions(record, settings=settings)
    groups = _subscription_groups(subscriptions)
    reports = []
    for (publisher_host, publisher_port, publisher_database), _ in groups:
        reports.append(
            delete_subscription_group(
                database_name,
                publisher_host,
                publisher_port,
                publisher_database,
                settings=settings,
            )
        )
    return {
        "database": database_name,
        "groups_deleted": len(reports),
        "reports": reports,
    }


def _select_local_database():
    databases = [
        record
        for record in list_databases()
        if record.scaledb_type in SUPPORTED_TYPES
    ]
    if not databases:
        print("Баз даних типу server або registrator не знайдено.")
        return None
    print("Оберіть локальну базу даних:")
    print_database_table(databases)
    print("0. Скасувати")

    choice = input("Ваш вибір: ").strip()
    if choice == "0":
        return None
    if not choice.isdigit() or not 1 <= int(choice) <= len(databases):
        raise ValueError("Невірний вибір бази даних")
    return databases[int(choice) - 1]


def main(
    argv=None,
    local_database=None,
    settings: DatabaseSettings | None = None,
) -> int:
    if not require_admin():
        return 1
    try:
        parser = argparse.ArgumentParser(
            prog="scale-subscription-delete",
            description="Видалити підписки локальної бази",
        )
        parser.add_argument("--database")
        parser.add_argument("--publisher-host")
        parser.add_argument("--publisher-port", type=int)
        parser.add_argument("--publisher-database")
        parser.add_argument("--yes", action="store_true")
        cli = parser.parse_args(argv or [])

        if cli.yes:
            if not cli.database:
                raise ValueError(
                    "Пакетний режим потребує --database"
                )
            if not (
                cli.publisher_host
                and cli.publisher_port
                and cli.publisher_database
            ):
                raise ValueError(
                    "Пакетний режим потребує --publisher-host, "
                    "--publisher-port і --publisher-database"
                )

        if cli.database:
            local_database = cli.database

        if local_database is None:
            selected = _select_local_database()
            if selected is None:
                print("Видалення підписок скасовано.")
                return 0
        elif isinstance(local_database, str):
            records = {record.name: record for record in list_databases()}
            selected = records.get(local_database)
            if selected is None or selected.scaledb_type not in SUPPORTED_TYPES:
                raise ValueError(
                    f"База {local_database!r} не знайдена або не має типу SCALE"
                )
        else:
            selected = local_database

        settings = settings or load_settings()
        if not settings.replication_address:
            raise ValueError(
                "Спочатку налаштуйте адресу цього вузла командою "
                "scale-subscription-add."
            )
        if (
            cli.publisher_host
            or cli.publisher_port
            or cli.publisher_database
        ):
            if not (
                cli.publisher_host
                and cli.publisher_port
                and cli.publisher_database
            ):
                raise ValueError(
                    "Для пакетного видалення групи потрібно передати "
                    "--publisher-host, --publisher-port і "
                    "--publisher-database"
                )
            if not cli.yes:
                raise ValueError(
                    "Пакетне видалення групи потребує параметр --yes"
                )
            report = delete_subscription_group(
                selected.name,
                canonical_replication_address(cli.publisher_host),
                cli.publisher_port,
                cli.publisher_database,
                settings=settings,
            )
        else:
            subscriptions = list_subscriptions(selected, settings=settings)
            choice = _select_publisher_group(subscriptions)
            if choice is None:
                print("Видалення підписок скасовано.")
                return 0

            (host, port, database), group = choice
            print(
                f"\nБаза-підписник: {selected.name} ({selected.scaledb_type})\n"
                f"Видавець: {host}:{port}/{database}\n"
                f"Буде видалено всю групу з {len(group)} підписок."
            )
            if cli.yes:
                confirmed = True
            else:
                confirmed = input(
                    "Підтвердити видалення групи? [y/N]: "
                ).strip().casefold() in ("y", "yes", "т", "так")
            if not confirmed:
                print("Видалення підписок скасовано.")
                return 0

            report = delete_subscription_group(
                selected.name,
                host,
                port,
                database,
                settings=settings,
            )
    except (EOFError, KeyboardInterrupt):
        print("\nВидалення підписок скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка видалення підписок: {error}")
        return 1

    print(f"Видалено локальні підписки: {len(report['deleted'])}.")
    if report["remote_slots_deferred"]:
        print(
            "Слоти прямої підписки залишено на видавці до другого кроку: "
            + ", ".join(report["remote_slots_deferred"])
        )
    if report["reverse_slots_removed"]:
        print(
            "Видалено слоти зворотньої реплікації: "
            + ", ".join(report["reverse_slots_removed"])
        )
    if report["hba_removed"]:
        print("Незмінене HBA-правило пакета видалено.")
        print(
            "Увага: воно також дозволяло звичайні підключення цієї ролі "
            "з вузла-партнера."
        )
    elif report["hba_retained"]:
        print("HBA-правило залишено без змін.")
    print(
        "Для завершення демонтажу запустіть видалення відповідної групи "
        "на вузлі-партнері."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=sys.argv[1:]) or 0)
