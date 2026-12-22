"""Shared command helpers for PostgreSQL administration."""

import configparser
import grp
import hashlib
import ipaddress
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
import tempfile

CONFIG_PATH = Path("/etc/scale-database/scale-database.conf")
CREDENTIALS_PATH = Path("/etc/scale-database/credentials.conf")
POSTGRESQL_CONFIG_ROOT = Path("/etc/postgresql")
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


@dataclass(frozen=True)
class DatabaseSettings:
    admin_user: str
    admin_password: str = field(repr=False)
    port: int
    default_encoding: str
    default_locale: str
    default_timezone: str
    replication_address: str | None = None


@dataclass(frozen=True)
class DatabaseRecord:
    name: str
    owner: str
    encoding: str
    collation: str
    character_type: str
    timezone: str
    scaledb_type: str | None


def print_database_table(databases: list[DatabaseRecord]) -> None:
    """Print database records in a numbered table."""
    print(
        f"{'№':>3}  "
        + f"{'Назва':<25} {'Тип':<14} {'Власник':<18} "
        f"{'Кодування':<10} {'LC_COLLATE':<20} {'LC_CTYPE':<20} "
        f"{'Часовий пояс'}"
    )
    print("-" * 133)
    for index, database in enumerate(databases, start=1):
        database_type = database.scaledb_type or "не SCALE"
        timezone = database.timezone or "—"
        print(
            f"{index:>3}  "
            + f"{database.name:<25.25} {database_type:<14.14} "
            f"{database.owner:<18.18} {database.encoding:<10.10} "
            f"{database.collation:<20.20} {database.character_type:<20.20} "
            f"{timezone}"
        )


def require_admin() -> bool:
    if os.geteuid() == 0:
        return True

    print(
        "Помилка: для виконання команд потрібні права адміністратора. "
        "Запустіть команду через sudo.",
        file=sys.stderr,
    )
    return False


def canonical_replication_address(value: str) -> str:
    """Canonicalize a literal IP address or stable DNS name without resolving it."""
    host = value.strip()
    if not host or any(character.isspace() for character in host):
        raise ValueError("Адреса вузла реплікації порожня або некоректна")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", host):
            raise ValueError("Вкажіть IP-адресу або DNS-ім'я вузла")
        host = host.rstrip(".").casefold()
        if (
            not host
            or host.startswith(".")
            or ".." in host
        ):
            raise ValueError("Некоректне DNS-ім'я вузла")
        if host == "localhost" or host.endswith(".localhost"):
            raise ValueError(
                "Для реплікації вкажіть адресу, доступну партнерському вузлу; "
                "localhost не підходить"
            )
        return host
    if getattr(address, "scope_id", None):
        raise ValueError("Адреса зі scope ID не підтримується для реплікації")
    if address.is_loopback:
        raise ValueError(
            "Для реплікації вкажіть адресу, доступну партнерському вузлу; "
            "loopback не підходить"
        )
    if address.is_unspecified:
        raise ValueError("Не можна використовувати невизначену адресу вузла")
    return address.compressed


def save_replication_address(address: str) -> str:
    """Persist the node's canonical peer-reachable address in the package config."""
    if os.geteuid() != 0:
        raise PermissionError("Потрібні права адміністратора для зміни конфігурації")
    canonical_address = canonical_replication_address(address)
    config = configparser.ConfigParser(interpolation=None)
    if not config.read(CONFIG_PATH, encoding="utf-8"):
        raise FileNotFoundError(f"Не вдалося прочитати конфігурацію {CONFIG_PATH}")
    if not config.has_section("replication"):
        config.add_section("replication")
    config.set("replication", "address", canonical_address)

    original_stat = CONFIG_PATH.stat()
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{CONFIG_PATH.name}.", dir=CONFIG_PATH.parent, text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as config_file:
            config.write(config_file)
        os.chown(temporary_name, original_stat.st_uid, original_stat.st_gid)
        os.chmod(temporary_name, stat.S_IMODE(original_stat.st_mode))
        os.replace(temporary_name, CONFIG_PATH)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return canonical_address


def remove_replication_peer_hba(
    peer_address: str,
    database: str,
    user: str,
) -> bool:
    """Remove only the exact, unmodified peer HBA fragment managed by this package."""
    if os.geteuid() != 0:
        raise PermissionError("Потрібні права адміністратора для зміни pg_hba.conf")
    if not IDENTIFIER_PATTERN.fullmatch(database):
        raise ValueError(f"Некоректна назва локальної бази даних: {database}")
    if not IDENTIFIER_PATTERN.fullmatch(user):
        raise ValueError(f"Некоректне ім'я ролі PostgreSQL: {user}")
    normalized_peer = canonical_replication_address(peer_address)
    try:
        address = ipaddress.ip_address(normalized_peer)
    except ValueError:
        hba_address = normalized_peer
    else:
        hba_address = f"{address}/{address.max_prefixlen}"

    config = configparser.ConfigParser(interpolation=None)
    if not config.read(CONFIG_PATH, encoding="utf-8"):
        raise FileNotFoundError(f"Не вдалося прочитати конфігурацію {CONFIG_PATH}")
    version, cluster, _, status = _selected_cluster(config)
    hba_directory = POSTGRESQL_CONFIG_ROOT / version / cluster / "pg_hba.d"
    if hba_directory.is_symlink():
        raise ValueError(f"Каталог pg_hba include не може бути symlink: {hba_directory}")
    identity = f"{database}\0{user}\0{hba_address}".encode("utf-8")
    filename = f"scale-database-peer-{hashlib.sha256(identity).hexdigest()[:16]}.conf"
    hba_path = hba_directory / filename
    if not hba_path.exists() and not hba_path.is_symlink():
        return False
    if hba_path.is_symlink() or not hba_path.is_file():
        raise ValueError(f"Неприпустимий файл правила pg_hba: {hba_path}")

    expected_contents = (
        "# Managed by scale-database; allow logical replication from one peer.\n"
        f"host    {database}        {user}        {hba_address}    scram-sha-256\n"
    )
    if hba_path.read_text(encoding="utf-8") != expected_contents:
        raise ValueError(
            f"Файл правила змінений; залишаю без змін: {hba_path}"
        )
    hba_path.unlink()
    if status == "online":
        subprocess.run(
            ["pg_ctlcluster", version, cluster, "reload"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    return True


def _read_credentials(path: Path) -> tuple[str, str]:
    if path.is_symlink():
        raise ValueError(f"Файл облікових даних не може бути символічним посиланням: {path}")
    metadata = path.stat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0:
        raise ValueError(f"Неприпустимий власник або тип файла облікових даних: {path}")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise ValueError(f"Файл облікових даних має бути доступним лише root: {path}")

    credentials = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8") as credentials_file:
            credentials.read_file(credentials_file)
        user = credentials.get("credentials", "admin_user")
        password = credentials.get("credentials", "admin_password")
    except (OSError, configparser.Error) as error:
        raise ValueError(f"Не вдалося прочитати файл облікових даних {path}: {error}") from error
    if not user or not password:
        raise ValueError("У файлі облікових даних відсутній користувач або пароль")
    if not IDENTIFIER_PATTERN.fullmatch(user):
        raise ValueError("Некоректне ім'я адміністратора PostgreSQL у credentials.conf")
    return user, password


def _selected_cluster(config: configparser.ConfigParser):
    configured_version = config.get("postgresql", "version", fallback="").strip()
    configured_cluster = config.get("postgresql", "cluster", fallback="").strip()
    if bool(configured_version) != bool(configured_cluster):
        raise ValueError(
            "У конфігурації потрібно вказати разом PostgreSQL version і cluster"
        )

    result = subprocess.run(
        ["pg_lsclusters", "--no-header"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    clusters = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 4:
            clusters.append((fields[0], fields[1], fields[2], fields[3]))

    if configured_version:
        matches = [
            cluster for cluster in clusters
            if cluster[0] == configured_version and cluster[1] == configured_cluster
        ]
    else:
        matches = clusters
    if len(matches) != 1:
        raise ValueError(
            f"Знайдено {len(matches)} відповідних PostgreSQL-кластерів. "
            "Вкажіть postgresql.version і postgresql.cluster у "
            f"{CONFIG_PATH}."
        )

    port_value = config.get("postgresql", "port", fallback="").strip()
    if port_value:
        try:
            port = int(port_value)
        except ValueError as error:
            raise ValueError("Порт PostgreSQL має бути цілим числом") from error
    else:
        try:
            port = int(matches[0][2])
        except ValueError as error:
            raise ValueError("Не вдалося визначити порт PostgreSQL-кластера") from error
    if not 1 <= port <= 65535:
        raise ValueError("Порт PostgreSQL має бути в діапазоні 1..65535")
    version, cluster, _, status = matches[0]
    return version, cluster, port, status


def _cluster_port(config: configparser.ConfigParser) -> int:
    return _selected_cluster(config)[2]


def load_settings() -> DatabaseSettings:
    config = configparser.ConfigParser(interpolation=None)
    if not config.read(CONFIG_PATH, encoding="utf-8"):
        raise FileNotFoundError(f"Не вдалося прочитати конфігурацію {CONFIG_PATH}")
    if not config.has_section("database_defaults"):
        raise ValueError("У конфігурації відсутня секція [database_defaults]")

    user, password = _read_credentials(CREDENTIALS_PATH)
    configured_replication_address = config.get(
        "replication", "address", fallback=""
    ).strip()
    return DatabaseSettings(
        admin_user=user,
        admin_password=password,
        port=_cluster_port(config),
        default_encoding=config.get("database_defaults", "encoding").strip(),
        default_locale=config.get(
            "database_defaults", "locale", fallback="uk_UA.UTF-8"
        ).strip(),
        default_timezone=config.get(
            "database_defaults", "timezone", fallback="Europe/Kyiv"
        ).strip(),
        replication_address=configured_replication_address or None,
    )


def connect_database(
    database: str, settings: DatabaseSettings | None = None
):
    from scale_dbms.database import DatabaseConnectionConfig, init_database

    settings = settings or load_settings()
    connection = init_database(DatabaseConnectionConfig(
        database=database,
        user=settings.admin_user,
        password=settings.admin_password,
        host="127.0.0.1",
        port=settings.port,
    ))
    connection.connect()
    return connection


def connect_admin(settings: DatabaseSettings | None = None):
    return connect_database("postgres", settings)


def add_replication_peer_hba(
    peer_address: str,
    database: str,
    user: str,
) -> Path:
    """Allow one remote peer role to connect to the selected local database."""
    if os.geteuid() != 0:
        raise PermissionError("Потрібні права адміністратора для зміни pg_hba.conf")
    if not IDENTIFIER_PATTERN.fullmatch(database):
        raise ValueError(f"Некоректна назва локальної бази даних: {database}")
    if not IDENTIFIER_PATTERN.fullmatch(user):
        raise ValueError(f"Некоректне ім'я ролі PostgreSQL: {user}")
    normalized_peer = canonical_replication_address(peer_address)
    try:
        address = ipaddress.ip_address(normalized_peer)
    except ValueError:
        hba_address = normalized_peer
    else:
        hba_address = f"{address}/{address.max_prefixlen}"

    config = configparser.ConfigParser(interpolation=None)
    if not config.read(CONFIG_PATH, encoding="utf-8"):
        raise FileNotFoundError(f"Не вдалося прочитати конфігурацію {CONFIG_PATH}")
    version, cluster, _, status = _selected_cluster(config)
    hba_directory = POSTGRESQL_CONFIG_ROOT / version / cluster / "pg_hba.d"
    if hba_directory.is_symlink():
        raise ValueError(f"Каталог pg_hba include не може бути symlink: {hba_directory}")
    hba_directory.mkdir(mode=0o750, parents=True, exist_ok=True)
    postgres_gid = grp.getgrnam("postgres").gr_gid
    os.chown(hba_directory, 0, postgres_gid)
    os.chmod(hba_directory, 0o750)

    identity = f"{database}\0{user}\0{hba_address}".encode("utf-8")
    filename = f"scale-database-peer-{hashlib.sha256(identity).hexdigest()[:16]}.conf"
    hba_path = hba_directory / filename
    contents = (
        "# Managed by scale-database; allow logical replication from one peer.\n"
        f"host    {database}        {user}        {hba_address}    scram-sha-256\n"
    )
    if hba_path.exists() or hba_path.is_symlink():
        if hba_path.is_symlink() or not hba_path.is_file():
            raise ValueError(f"Неприпустимий файл правила pg_hba: {hba_path}")
        if hba_path.read_text(encoding="utf-8") != contents:
            raise ValueError(
                f"Файл правила pg_hba існує, але має неочікуваний вміст: {hba_path}"
            )
    else:
        fd, temporary_name = tempfile.mkstemp(
            prefix=".scale-database-peer.", dir=hba_directory, text=True
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as hba_file:
                hba_file.write(contents)
            os.chown(temporary_name, 0, postgres_gid)
            os.chmod(temporary_name, 0o640)
            os.replace(temporary_name, hba_path)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    if status != "online":
        raise RuntimeError(
            f"Правило збережено у {hba_path}, але PostgreSQL-кластер "
            f"{version}/{cluster} не запущений; запустіть його та перезавантажте конфігурацію"
        )
    subprocess.run(
        ["pg_ctlcluster", version, cluster, "reload"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return hba_path


def validate_replication_role(connection, user: str) -> None:
    """Require the local peer role to authenticate and use logical replication."""
    if not IDENTIFIER_PATTERN.fullmatch(user):
        raise ValueError(f"Некоректне ім'я ролі PostgreSQL: {user}")
    cursor = connection.execute_sql(
        """
        SELECT rolcanlogin AND (rolreplication OR rolsuper)
        FROM pg_roles
        WHERE rolname = %s
        """,
        (user,),
    )
    try:
        row = cursor.fetchone()
    finally:
        cursor.close()
    if row is None or not row[0]:
        raise ValueError(
            f"Роль {user!r} має існувати, мати LOGIN і REPLICATION "
            "або SUPERUSER, щоб приймати логічну реплікацію"
        )


def quote_identifier(value: str) -> str:
    if "\x00" in value:
        raise ValueError("SQL-ідентифікатор не може містити нульовий байт")
    return '"' + value.replace('"', '""') + '"'


def quote_literal(value: str) -> str:
    if "\x00" in value:
        raise ValueError("SQL-значення не може містити нульовий байт")
    return "'" + value.replace("'", "''") + "'"


def list_databases() -> list[DatabaseRecord]:
    from scale_dbms.schema.schema_info import SchemaInfo

    settings = load_settings()
    connection = connect_admin(settings=settings)
    try:
        cursor = connection.execute_sql(
            """
                SELECT d.datname,
                       pg_get_userbyid(d.datdba),
                       pg_encoding_to_char(d.encoding),
                       d.datcollate,
                       d.datctype,
                       d.datallowconn,
                       (
                           SELECT split_part(setting.value, '=', 2)
                           FROM pg_db_role_setting s
                           CROSS JOIN LATERAL unnest(s.setconfig) AS setting(value)
                           WHERE s.setdatabase = d.oid
                             AND s.setrole = 0
                             AND left(lower(setting.value), 9) = 'timezone='
                           LIMIT 1
                       )
                FROM pg_database d
                WHERE NOT d.datistemplate
                  AND d.datname <> 'postgres'
                ORDER BY d.datname
            """
        )
        try:
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()

    records = []
    for (
        name,
        owner,
        encoding,
        collation,
        character_type,
        allow_connections,
        timezone,
    ) in rows:
        scaledb_type = None
        if allow_connections:
            database = connect_database(name, settings=settings)
            try:
                cursor = database.execute_sql(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM pg_type
                        WHERE typname = 'sc_scaledb_type'
                          AND typnamespace = (
                              SELECT oid FROM pg_namespace WHERE nspname = 'public'
                          )
                    )
                    """
                )
                try:
                    has_scale_schema = cursor.fetchone()[0]
                finally:
                    cursor.close()
                scaledb_type = (
                    SchemaInfo(database).get_scaledb_type()
                    if has_scale_schema
                    else None
                )
            finally:
                database.close()
        records.append(
            DatabaseRecord(
                name=name,
                owner=owner,
                encoding=encoding,
                collation=collation,
                character_type=character_type,
                timezone=timezone or "",
                scaledb_type=scaledb_type or None,
            )
        )
    return [
        record
        for record in records
        if record.scaledb_type in {"server", "registrator"}
    ]
