# GitHub Release guide

## Перед публікацією

Не позначайте release як стабільний production-реліз, доки не завершено
реальні integration-тести на серверах реєстратора та сервера.

1. Перевірити версію в `debian-package/DEBIAN/control`.
2. Перевірити залежність від правильної версії `scale-dbms`.
3. Прогнати unit-тести обох пакетів.
4. Прогнати integration-тести на реальному Ubuntu/PostgreSQL.
5. Зібрати `.deb` через `dpkg-deb --root-owner-group --build`.
6. Перевірити SHA256 контрольні суми.
7. Перевірити встановлення й оновлення в чистій VM.

## Створення release у GitHub

Для двох окремих репозиторіїв створюйте release у кожному репозиторії.

Приклад через GitHub CLI:

```bash
gh release create v1.0.68 \
  --repo OWNER/scale-dbms \
  --title "scale-dbms 1.0.68" \
  --notes-file RELEASE-NOTES.md \
  scale-dbms_1.0.68_all.deb
```

```bash
gh release create v1.1.83 \
  --repo OWNER/scale-database \
  --title "scale-database 1.1.83" \
  --notes-file RELEASE-NOTES.md \
  scale-database_1.1.83_all.deb
```

Для одного release-пакета можна завантажити обидва файли в release
`scale-database`; але тоді у release notes явно вкажіть сумісні версії:

- `scale-dbms >= 1.0.68`;
- `scale-database 1.1.83`.

## Назва релізу

```text
scale-dbms 1.0.68
scale-database 1.1.83
```

## Release notes

Мінімальний шаблон:

```markdown
## Що змінено
- ...

## Встановлення
sudo apt install ./scale-dbms_1.0.68_all.deb ./scale-database_1.1.83_all.deb

## Breaking changes
- ...

## Integration status
- Ubuntu/PostgreSQL versions: ...
- Registrator/server replication: ...
- Two-node removal: ...

## Checksums
SHA256:
...
```

## Контрольні суми

```bash
sha256sum scale-dbms_1.0.68_all.deb \
  scale-database_1.1.83_all.deb
```

Додайте обидва рядки до release notes або окремого `.sha256sum` asset.
