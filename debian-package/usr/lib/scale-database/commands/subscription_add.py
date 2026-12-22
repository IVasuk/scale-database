"""Create logical-replication subscriptions for a SCALE database."""

import argparse
import getpass
import re
import sys
from dataclasses import replace

from scale_dbms.schema.schema_manager import (
    PublisherUnavailableError,
    SchemaManager,
)

if __package__:
    from ._common import (
        DatabaseSettings,
        add_replication_peer_hba,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
        validate_replication_role,
    )
else:
    from _common import (
        DatabaseSettings,
        add_replication_peer_hba,
        canonical_replication_address,
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
        validate_replication_role,
    )


SUPPORTED_TYPES = {"server", "registrator"}
REMOTE_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_not_self_subscription(
    local_database: str,
    local_address: str,
    remote_host: str,
    remote_database: str,
) -> None:
    """Reject creating a subscription from a database to itself."""
    local_address = canonical_replication_address(local_address)
    remote_host = canonical_replication_address(remote_host)
    if (
        local_address == remote_host
        and local_database == remote_database
    ):
        raise ValueError(
            f"Не можна створювати підписку бази {local_database!r} на саму себе"
        )


def validate_connection_parameters(
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
) -> None:
    """Validate remote publisher connection parameters before database changes."""
    canonical_replication_address(host)
    if not 1 <= port <= 65535:
        raise ValueError("Порт має бути в діапазоні 1..65535")
    if not REMOTE_IDENTIFIER_PATTERN.fullmatch(database):
        raise ValueError("Некоректна назва віддаленої бази даних")
    if not REMOTE_IDENTIFIER_PATTERN.fullmatch(user):
        raise ValueError("Некоректне ім'я користувача віддаленої бази даних")
    if not password:
        raise ValueError("Пароль віддаленої бази даних не може бути порожнім")


def subscription_add(
    local_database: str,
    remote_host: str,
    remote_port: int,
    remote_database: str,
    remote_user: str,
    remote_password: str,
    peer_address: str,
    deferred: bool = False,
    settings: DatabaseSettings | None = None,
) -> bool:
    """Configure inbound peer access and create or defer logical subscriptions."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    settings = settings or load_settings()
    local_address = getattr(settings, "replication_address", None)
    if not local_address:
        raise ValueError(
            "Не налаштована адреса цього вузла для логічної реплікації"
        )
    local_address = canonical_replication_address(local_address)
    remote_host = canonical_replication_address(remote_host)
    validate_not_self_subscription(
        local_database,
        local_address,
        remote_host,
        remote_database,
    )
    validate_connection_parameters(
        remote_host,
        remote_port,
        remote_database,
        remote_user,
        remote_password,
    )

    records = {record.name: record for record in list_databases()}
    record = records.get(local_database)
    if record is None or record.scaledb_type not in SUPPORTED_TYPES:
        raise ValueError(
            f"База {local_database!r} не знайдена або не має типу SCALE"
        )

    expected_remote_type = (
        "server" if record.scaledb_type == "registrator" else "registrator"
    )
    local_connection = connect_database(local_database, settings=settings)
    try:
        validate_replication_role(local_connection, settings.admin_user)
        hba_path = add_replication_peer_hba(
            peer_address,
            local_database,
            settings.admin_user,
        )
        print(
            f"Локальна база: {record.name} ({record.scaledb_type})\n"
            f"Віддалений видавець: {remote_database} ({expected_remote_type}) "
            f"на {remote_host}:{remote_port}\n"
            f"Правило доступу для вузла {peer_address}: {hba_path}"
        )
        manager = SchemaManager(local_connection)
        deferred = manager.create_subscriptions(
            variant="all",
            host=remote_host,
            port=remote_port,
            dbname=remote_database,
            user=remote_user,
            password=remote_password,
            deferred=deferred,
            subscriber_host=local_address,
            subscriber_port=settings.port,
        )
        reverse_slots = manager.prepare_reverse_slots(
            subscriber_host=remote_host,
            subscriber_port=remote_port,
            subscriber_dbname=remote_database,
            publisher_host=local_address,
            publisher_port=settings.port,
        )
        if reverse_slots:
            print(
                "Підготовлено слоти для зворотньої реплікації: "
                + ", ".join(reverse_slots)
            )

        activated = []
        if deferred:
            print(
                "Віддалений крок пропущено, бо видавець недоступний. "
                "Підписки створено локально у відкладеному стані; запустіть "
                "команду на вузлі-партнері, коли він буде доступний."
            )
        else:
            try:
                activated = manager.activate_remote_subscriptions(
                    subscriber_host=remote_host,
                    subscriber_port=remote_port,
                    subscriber_dbname=remote_database,
                    subscriber_user=remote_user,
                    subscriber_password=remote_password,
                    expected_publications=(
                        ("sc_status", "sc_calculations", "sc_photos")
                        if record.scaledb_type == "registrator"
                        else ("sc_calculations_delete", "sc_photos_delete")
                    ),
                    copy_data=record.scaledb_type == "registrator",
                    publisher_host=local_address,
                )
            except PublisherUnavailableError as error:
                print(
                    f"Віддалені підписки поки не активовано: {error}",
                    file=sys.stderr,
                )
            if activated:
                print("Активовано віддалені підписки: " + ", ".join(activated))
            else:
                print(
                    "На віддаленій базі немає відповідної відкладеної групи; "
                    "вона створюється локально під час запуску команди на тому вузлі."
                )
    finally:
        local_connection.close()
    return deferred or not activated


def _prompt_value(label: str) -> str:
    while True:
        value = input(f"{label}: ").strip()
        if value:
            return value
        print("Значення не може бути порожнім.")


def _select_local_database():
    databases = [
        record
        for record in list_databases()
        if record.scaledb_type in SUPPORTED_TYPES
    ]
    if not databases:
        print("Баз даних типу server або registrator не знайдено.")
        return None

    print("Оберіть локальну базу даних, у якій створити підписки:")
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
            prog="scale-subscription-add",
            description="Додати підписку логічної реплікації",
        )
        parser.add_argument("--database")
        parser.add_argument("--publisher-host")
        parser.add_argument("--publisher-port", type=int, default=5432)
        parser.add_argument("--publisher-database")
        parser.add_argument("--publisher-user")
        parser.add_argument("--publisher-password")
        parser.add_argument("--publisher-password-file")
        parser.add_argument("--publisher-password-stdin", action="store_true")
        parser.add_argument("--yes", action="store_true")
        cli = parser.parse_args(argv or [])
        password_sources = sum(
            value is not None
            for value in (
                cli.publisher_password,
                cli.publisher_password_file,
                cli.publisher_password_stdin,
            )
        )
        if password_sources > 1:
            raise ValueError(
                "Передайте пароль видавця лише одним способом: "
                "--publisher-password, --publisher-password-file "
                "або --publisher-password-stdin"
            )
        if cli.publisher_password_file:
            try:
                with open(
                    cli.publisher_password_file,
                    encoding="utf-8",
                ) as password_file:
                    cli.publisher_password = password_file.read().strip()
            except OSError as error:
                raise ValueError(
                    f"Не вдалося прочитати файл пароля видавця: "
                    f"{cli.publisher_password_file}"
                ) from error
        elif cli.publisher_password_stdin:
            cli.publisher_password = sys.stdin.readline().strip()
        publisher_fields = (
            cli.publisher_host,
            cli.publisher_database,
            cli.publisher_user,
            cli.publisher_password,
        )
        if any(publisher_fields) and not all(publisher_fields):
            raise ValueError(
                "Пакетний режим потребує --publisher-host, "
                "--publisher-database, --publisher-user і "
                "--publisher-password"
            )
        if any(publisher_fields) and not cli.database:
            raise ValueError(
                "Пакетний режим потребує параметр --database"
            )
        if cli.database and any(publisher_fields) and not cli.yes:
            raise ValueError(
                "Пакетне додавання підписки потребує параметр --yes"
            )

        if cli.database:
            databases = {
                item.name: item
                for item in list_databases()
                if item.scaledb_type in SUPPORTED_TYPES
            }
            selected = databases.get(cli.database)
            if selected is None:
                raise ValueError(
                    f"База {cli.database!r} не знайдена або не має типу SCALE"
                )
        else:
            selected = _select_local_database()
            if selected is None:
                print("Додавання підписок скасовано.")
                return 0

        settings = load_settings()
        if not settings.replication_address:
            raise ValueError(
                "Не налаштована адреса цього вузла для логічної реплікації. "
                "Вкажіть її під час встановлення пакета або в секції "
                "[replication] файла /etc/scale-database/scale-database.conf."
            )
        settings = replace(
            settings,
            replication_address=canonical_replication_address(
                settings.replication_address
            ),
        )
        deferred = False

        print(
            f"\nСтворення групи підписок для бази даних "
            f"{selected.name} ({selected.scaledb_type}).\n"
            f"Для локальної бази типу {selected.scaledb_type} "
            "потрібні параметри віддаленої бази-видавця."
        )
        if cli.publisher_host:
            remote_host = canonical_replication_address(cli.publisher_host)
        else:
            remote_host = canonical_replication_address(
                _prompt_value("Адреса сервера-видавця")
            )
        if cli.publisher_host:
            remote_port_value = str(cli.publisher_port)
        else:
            remote_port_value = input(
                "Порт сервера-видавця [5432]: "
            ).strip() or "5432"
        try:
            remote_port = int(remote_port_value)
        except ValueError as error:
            raise ValueError("Порт має бути цілим числом") from error
        remote_database = (
            cli.publisher_database
            if cli.publisher_database
            else _prompt_value("Назва віддаленої бази даних")
        )
        remote_user = (
            cli.publisher_user
            if cli.publisher_user
            else _prompt_value(
                "Користувач видавця (потрібні LOGIN і REPLICATION або SUPERUSER)"
            )
        )
        remote_password = (
            cli.publisher_password
            if cli.publisher_password is not None
            else getpass.getpass("Пароль віддаленої бази даних: ")
        )
        peer_address = remote_host
        validate_connection_parameters(
            remote_host,
            remote_port,
            remote_database,
            remote_user,
            remote_password,
        )
        validate_not_self_subscription(
            selected.name,
            settings.replication_address,
            remote_host,
            remote_database,
        )
        expected_remote_type = (
            "server" if selected.scaledb_type == "registrator" else "registrator"
        )
        print(
            f"\nБаза-підписник: {selected.name} ({selected.scaledb_type})\n"
            f"Адреса цього вузла для партнера: "
            f"{settings.replication_address}:{settings.port}\n"
            f"Видавець: {remote_database} ({expected_remote_type}) "
            f"на {remote_host}:{remote_port}\n"
            f"Адреса вузла для локального pg_hba.conf: "
            f"{peer_address}, роль {settings.admin_user}\n"
            "Спочатку буде виконано спробу активного підключення; "
            "якщо видавець недоступний, підписки буде створено відкладено."
        )
        if not cli.yes:
            if input("Створити підписки? [y/N]: ").strip().casefold() not in (
                "y",
                "yes",
                "т",
                "так",
            ):
                print("Додавання підписок скасовано.")
                return 0

        deferred = subscription_add(
            selected.name,
            remote_host,
            remote_port,
            remote_database,
            remote_user,
            remote_password,
            peer_address,
            deferred,
            settings,
        )
    except (EOFError, KeyboardInterrupt):
        print("\nДодавання підписок скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка додавання підписок: {error}")
        return 1

    if deferred:
        print(
            "Видавець недоступний; відкладені підписки створено. "
            "Повторно запустіть команду, коли з'єднання стане доступним, "
            "щоб завершити активацію."
        )
    else:
        print("Підписки налаштовано.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
