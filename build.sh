#!/bin/sh
# Зупиняти скрипт при будь-якій помилці
set -e

APP_NAME="scale-database"
SOURCE_DIR="src"
LIB_DIR="debian-package/usr/lib/$APP_NAME"
BIN_DIR="debian-package/usr/bin"
CONTROL_FILE="debian-package/DEBIAN/control"

if [ ! -d "$SOURCE_DIR/commands" ]; then
    echo "Помилка: папку $SOURCE_DIR/commands не знайдено!"
    exit 1
fi

echo "=== 1. Інкремент версії пакета ==="
if [ -f "$CONTROL_FILE" ]; then
    CURRENT_VERSION=$(grep -i "^Version:" "$CONTROL_FILE" | awk '{print $2}')
    BASE_VERSION=$(echo "$CURRENT_VERSION" | awk -F. '{print $1"."$2}')
    PATCH_VERSION=$(echo "$CURRENT_VERSION" | awk -F. '{print $3}')
    
    NEW_PATCH=$((PATCH_VERSION + 1))
    NEW_VERSION="${BASE_VERSION}.${NEW_PATCH}"
    
    sed -i "s/^Version:.*/Version: ${NEW_VERSION}/I" "$CONTROL_FILE"
    echo "Версію успішно оновлено: $CURRENT_VERSION -> $NEW_VERSION"
else
    echo "Помилка: Файл $CONTROL_FILE не знайдено!"
    exit 1
fi

echo "=== 2. Очищення старої збірки ==="
rm -rf "$LIB_DIR" "$BIN_DIR" "debian-package/opt/$APP_NAME"
mkdir -p "$LIB_DIR" "$BIN_DIR"

echo "=== 3. Копіювання Python-файлів у /usr/lib/$APP_NAME ==="
if ! find "$SOURCE_DIR" -type f -name '*.py' -print -quit | grep -q .; then
    echo "Помилка: Python-файли у $SOURCE_DIR не знайдено!"
    exit 1
fi
find "$SOURCE_DIR" -type f -name '*.py' -print |
    while IFS= read -r source_file; do
        relative_path=${source_file#"$SOURCE_DIR"/}
        target_file="$LIB_DIR/$relative_path"
        mkdir -p "$(dirname "$target_file")"
        install -m 0644 "$source_file" "$target_file"
    done

echo "=== 3.5 Створення команд у /usr/bin ==="
cat > "$BIN_DIR/scale-database" <<EOF
#!/bin/sh
exec python3 /usr/lib/$APP_NAME/main.py "\$@"
EOF
chmod 0755 "$BIN_DIR/scale-database"

command_count=0
for command_file in "$SOURCE_DIR"/commands/*.py; do
    [ -f "$command_file" ] || continue
    module_name=${command_file##*/}
    module_name=${module_name%.py}
    case "$module_name" in
        _*) continue ;;
    esac
    case "$module_name" in
        ''|*[!A-Za-z0-9_-]*)
        echo "Помилка: неприпустима назва команди: $module_name"
        exit 1
            ;;
    esac
    command_name=$(printf '%s' "$module_name" | tr '_' '-')
    case "$command_name" in
        scale-*) ;;
        *) command_name="scale-$command_name" ;;
    esac
    cat > "$BIN_DIR/$command_name" <<EOF
#!/bin/sh
exec python3 /usr/lib/$APP_NAME/commands/$module_name.py "\$@"
EOF
    chmod 0755 "$BIN_DIR/$command_name"
    command_count=$((command_count + 1))
done
if [ "$command_count" -eq 0 ]; then
    echo "Помилка: команди у $SOURCE_DIR/commands не знайдено!"
    exit 1
fi

echo "=== 4. Перевірка прав на системні скрипти ==="
chmod 644 debian-package/DEBIAN/control
chmod 644 debian-package/DEBIAN/templates
chmod +x debian-package/DEBIAN/config
chmod +x debian-package/DEBIAN/postinst
chmod +x debian-package/DEBIAN/prerm
chmod +x debian-package/DEBIAN/postrm

echo "=== 5. Збірка .deb пакета ==="
dpkg-deb --root-owner-group --build debian-package "${APP_NAME}_${NEW_VERSION}_all.deb"

echo "=== Успіх! Пакет ${APP_NAME}_${NEW_VERSION}_all.deb зібрано ==="
