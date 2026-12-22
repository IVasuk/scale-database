# scale-database

`scale-database` — Debian-пакет для налаштування PostgreSQL-кластера SCALE:
створення та видалення SCALE-баз, двосторонньої логічної реплікації,
управління ваговими точками й перевірки стану replication slots.

Пакет сумісний з `scale-dbms` і встановлює інструментальні команди в `/usr/bin`.

> Поточний статус: staging. Перед production-встановленням потрібні
> інтеграційні перевірки на реальних серверах PostgreSQL та Ubuntu.

## Пакети поточного релізу

- `scale-dbms_1.0.68_all.deb`
- `scale-database_1.1.83_all.deb`

Пакет `scale-database` залежить від `scale-dbms >= 1.0.68`.

## Вимоги

- Ubuntu/Debian з PostgreSQL 18 або підтримуваною версією пакета;
- права адміністратора через `sudo`;
- мережевий доступ до TCP-порту PostgreSQL (`5432` або налаштований порт);
- доступна адреса локального вузла для партнерів;
- firewall і `listen_addresses`, які дозволяють логічну реплікацію.

Перевірити мережеві інтерфейси:

```bash
ip -br addr
```

Не використовуйте `127.0.0.1`, `::1` або `localhost` як адресу партнера.
Введіть адресу мережевого інтерфейсу без CIDR-маски, наприклад
`192.168.10.25`.

## Встановлення

Встановіть пакети разом і з увімкненням debconf-питань:

```bash
sudo apt install ./scale-dbms_1.0.68_all.deb \
  ./scale-database_1.1.83_all.deb
```

Під час встановлення задаються:

- реплікаційна адреса цього вузла;
- timezone для нових баз;
- locale для нових баз;
- ім’я PostgreSQL-адміністратора;
- пароль PostgreSQL-адміністратора.

Налаштування повторно можна переглянути так:

```bash
sudo dpkg-reconfigure scale-database
```

Основна конфігурація зберігається в:

```text
/etc/scale-database/scale-database.conf
```

Секрети зберігаються окремо в:

```text
/etc/scale-database/credentials.conf
```

Не комітьте файл із секретами до Git або прикріплюйте його до issue.

## Інтерактивне керування

Запуск головного меню:

```bash
sudo scale-database
```

Меню зберігає вибраний пункт після повернення з команди.

Основні команди:

| Команда | Дія |
|---|---|
| `scale-database-list` | Список баз SCALE |
| `scale-database-add` | Додати базу SCALE |
| `scale-database-delete` | Видалити базу SCALE |
| `scale-subscription-list` | Показати підписки та replication slots |
| `scale-subscription-add` | Додати двосторонню реплікацію |
| `scale-subscription-delete` | Видалити групу підписок |
| `scale-list` | Показати вагові точки |
| `scale-add` | Створити або оновити вагову точку |
| `scale-connect` | Створити або редагувати COM-з’єднання |
| `scale-disconnect` | Видалити COM-з’єднання |
| `scale-delete` | Видалити одну або всі вагові точки |

Кожна окрема команда може запускатися без головного меню:

```bash
sudo scale-database-list
sudo scale-subscription-list --database reg1
sudo scale-delete --database reg1 --name "Ваги 1.1" --yes
```

## Пакетний режим

Кожна core-команда має явний `main(argv=None)` і може використовуватися з
Python або GUI-клієнтом. Для CLI пакетний режим використовує аргументи
`argparse`.

Приклад створення бази:

```bash
sudo scale-database-add \
  --name reg1 \
  --type registrator \
  --yes
```

Приклад видалення бази:

```bash
sudo scale-database-delete --name reg1 --yes
```

Базу не можна видаляти, доки в ній є підписки або локальні managed slots.
Спочатку видаліть підписки:

```bash
sudo scale-subscription-delete \
  --database reg1 \
  --publisher-host 192.168.10.25 \
  --publisher-port 5432 \
  --publisher-database serv1 \
  --yes
```

Приклад створення вагової точки:

```bash
sudo scale-add \
  --database reg1 \
  --name "Ваги 1.1" \
  --model A9 \
  --indications net tare gross \
  --basic-indication net \
  --yes
```

Приклад підключення або оновлення COM-порту:

```bash
sudo scale-connect \
  --database reg1 \
  --name "Ваги 1.1" \
  --port /dev/ttyUSB0 \
  --baudrate 9600 \
  --sleep-timeout 0.45 \
  --command-timeout 1 \
  --yes
```

## Керування паролями в пакетному режимі

Не передавайте пароль реплікації або камери як аргументу в історії shell.
Використовуйте stdin або файл із правами тільки для root.

```bash
printf '%s\n' 'пароль-партнера' |
  sudo scale-subscription-add \
    --database reg1 \
    --publisher-host 192.168.10.25 \
    --publisher-port 5432 \
    --publisher-database serv1 \
    --publisher-user scale \
    --publisher-password-stdin \
    --yes
```

Файл:

```bash
sudo chmod 600 /run/scale-camera-password
sudo scale-add \
  --database reg1 \
  --name "Ваги 1.1" \
  --model A9 \
  --indications net tare \
  --basic-indication net \
  --camera \
  --camera-ip 192.168.10.40 \
  --camera-user admin \
  --camera-password-file /run/scale-camera-password \
  --camera-model HIKVISION \
  --yes
```

## Двостороння реплікація

На кожному вузлі:

1. Встановіть і налаштуйте `scale-dbms` та `scale-database`.
2. Вкажіть peer-reachable адресу вузла під час встановлення.
3. Створіть підписки з `registrator` у `server` і навпаки.
4. Перевірте стан у `scale-subscription-list`.

Демонтаж теж двоетапний:

1. На першому вузлі видаліть локальні підписки та зворотні слоти.
2. Запустіть видалення відповідної групи на партнері.
3. Перевірте обидві бази через `scale-subscription-list`.

Не видаляйте базу, доки в ній є підписки або managed SCALE slots.

## Видалення пакетів

Збереження PostgreSQL-даних під час `remove`:

```bash
sudo apt remove scale-database scale-dbms
```

Повне видалення конфігурації й секретів:

```bash
sudo apt purge scale-database
```

Purge не видаляє PostgreSQL-роль, бази даних або кластер.

## Публікація GitHub Release

Реліз має містити:

- `scale-dbms_<version>_all.deb`;
- `scale-database_<version>_all.deb`;
- SHA256-файли для перевірки;
- release notes з мінімальною версією PostgreSQL;
- зміни конфігурації та міграційні кроки.

Приклад перевірки контрольної суми:

```bash
sha256sum scale-dbms_1.0.68_all.deb
sha256sum scale-database_1.1.83_all.deb
```

Приклад встановлення release-версій:

```bash
sudo apt install ./scale-dbms_1.0.68_all.deb \
  ./scale-database_1.1.83_all.deb
```

Перед production release обов’язкові integration-тести на реальних серверах
реєстратора та сервера.
