scale-database

Пакет призначений для налаштування серверу баз даних postgresql при встановленні, а також для скидання налаштувань серверу баз даних postresql та видалення баз даних при видаленні пакету.

Дії при встановленні/перевстановленні:
1. Встановлювач запитує назву кодової сторінки та часової зони для postgresql та налаштовує їх для машини та кластера
    timedatectl set-timezone "$TARGET_TZ" || true
    locale-gen "$TARGET_LOCALE" || true
    update-locale
2. Встановлювач змінює параметри сервера для логічної реплікації через Alter System
    sudo -u postgres psql -c "ALTER SYSTEM SET wal_level = 'logical';"
    sudo -u postgres psql -c "ALTER SYSTEM SET max_wal_senders = 20;"
    sudo -u postgres psql -c "ALTER SYSTEM SET max_replication_slots = 20;"
    sudo -u postgres psql -c "ALTER SYSTEM SET timezone = '${TARGET_TZ}';"
    sudo -u postgres psql -c "ALTER SYSTEM SET log_timezone = '${TARGET_TZ}';"
    sudo -u postgres psql -c "ALTER SYSTEM SET listen_addresses = '*';"
3. Встановлювач перевіряє/додає директиву include_dir у файлі pg_hba.conf. Правила HBA зберігаються в окремому каталозі pg_hba.d, а не в PostgreSQL conf.d.
    PG_VERSION=$(psql --version | awk '{print $3}' | cut -d. -f1)
    HBA_CONF="/etc/postgresql/${PG_VERSION}/main/pg_hba.conf"
    HBA_DIR="/etc/postgresql/${PG_VERSION}/main/pg_hba.d"

    mkdir -p "$HBA_DIR"
    chown postgres:postgres "$HBA_DIR"
    chmod 750 "$HBA_DIR"

    if [ -f "$HBA_CONF" ]; then
        sed -i "/# Підключення налаштувань доступу реплікації/d" "$HBA_CONF"
        sed -i "/include_dir pg_hba.d/d" "$HBA_CONF"
        sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$HBA_CONF"
    fi

    if [ -f "$HBA_CONF" ] && ! grep -q "include_dir pg_hba.d" "$HBA_CONF"; then
        printf "\n# Підключення налаштувань доступу реплікації\ninclude_dir pg_hba.d\n" >> "$HBA_CONF"
        echo " -> Директива include_dir успішно додана в pg_hba.conf" >&2
    else
        echo " -> Налаштування include_dir вже присутнє в pg_hba.conf, пропуск." >&2
    fi
4. Встановлювач перевіряє/створює файл scale_local_access.conf с записами для логічної реплікації, на випадок коли база даних сервера та реєстратора знаходяться на одній машині
    LOCAL_HBA_FILE="$HBA_DIR/scale_local_access.conf"
    printf "host    all             all               127.0.0.1/32         scram-sha-256\n" > "$LOCAL_HBA_FILE"
    printf "host    replication     all               127.0.0.1/32         scram-sha-256\n" >> "$LOCAL_HBA_FILE"
    chown postgres:postgres "$LOCAL_HBA_FILE"
    chmod 640 "$LOCAL_HBA_FILE"
5. Встановлювач перевіряє/створює конфігураційний файл в каталозі /etc/default/scale-database
6. Встановлювач створює в системі команди:
    scale-add-database
    scale-delete-database
    scale-list-database
    scale-add-registrator
    scale-delete-registrator
    scale-list-registrator
    scale-add
    scale-delete
    scale-list
    scale-connect
    scale-disconnect

Дії при видаленні (remove)
