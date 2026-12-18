# Резервное копирование и восстановление

## Команда `backup_system`

Реализована management-команда `core/management/commands/backup_system.py`.

```bash
# Архив в каталог по умолчанию <проект>/backups (БД + media)
.venv/bin/python manage.py backup_system

# Свой каталог, хранить 7 последних архивов
.venv/bin/python manage.py backup_system --output /var/backups/ncis-kve --keep 7

# Без media (только БД)
.venv/bin/python manage.py backup_system --no-media

# Не удалять старые архивы
.venv/bin/python manage.py backup_system --keep 0
```

Параметры:

- `--output` — каталог для архивов (по умолчанию `BASE_DIR/backups`).
- `--keep N` — сколько последних архивов оставить (по умолчанию 7; `0` — не удалять).
- `--no-media` — не включать `MEDIA_ROOT`.

## Состав архива

Имя: `ncis_kve_backup_YYYYMMDD_HHMMSS_ffffff.zip`.

- `db.sqlite3` — согласованная копия SQLite, созданная через `sqlite3.Connection.backup()` (безопасно при работающем приложении).
- Для не-SQLite СУБД — `database.json` (JSON-дамп Django `dumpdata`).
- `media/...` — содержимое `MEDIA_ROOT` (если не указан `--no-media`).
- `manifest.json` — `created_at`, `database_vendor`, `database_entry`, `media_included`, `media_root`, `media_files` (количество файлов media).
- Ротация удаляет самые старые `ncis_kve_backup_*.zip` сверх `--keep` и сообщает об этом в выводе. Если каталог `--output` находится внутри `MEDIA_ROOT`, файлы архивов в него не включаются.

Примечание для разработки: тесты бэкапа используют `TransactionTestCase`, потому что `sqlite3.backup()` внутри незавершённой транзакции `TestCase` блокируется.

## Восстановление

1. Остановите сервис: `sudo systemctl stop ncis-kve`.
2. Сделайте страховочную копию текущих данных (БД и `MEDIA_ROOT`).
3. Распакуйте архив во временный каталог:
   ```bash
   mkdir -p /tmp/ncis-restore && cd /tmp/ncis-restore
   unzip /var/backups/ncis-kve/ncis_kve_backup_YYYYMMDD_HHMMSS_ffffff.zip
   ```
4. Проверьте `manifest.json`.
5. Замените БД по пути `DJANGO_DB_PATH` (по умолчанию `<проект>/db.sqlite3`):
   ```bash
   sudo install -o ncis -g ncis -m 640 db.sqlite3 /var/lib/ncis-kve/db.sqlite3
   ```
   Удалите рядом старые `db.sqlite3-wal` и `db.sqlite3-shm`, если они есть.
6. При наличии `media/` восстановите каталог `DJANGO_MEDIA_ROOT` с сохранением владельца:
   ```bash
   sudo rsync -a --delete media/ /var/lib/ncis-kve/media/
   sudo chown -R ncis:ncis /var/lib/ncis-kve/media
   ```
7. Проверьте целостность и миграции:
   ```bash
   sudo -u ncis /opt/ncis_kve/.venv/bin/python /opt/ncis_kve/manage.py check
   sudo -u ncis /opt/ncis_kve/.venv/bin/python /opt/ncis_kve/manage.py migrate --check
   ```
   Если `migrate --check` показывает неприменённые миграции (архив старше кода), выполните `migrate`.
8. Запустите сервис: `sudo systemctl start ncis-kve` и проверьте вход, скачивание документа и чат с вложением.

## Автоматизация

Пример cron (ежедневно в 02:30, хранить 14 копий):

```cron
30 2 * * * cd /opt/ncis_kve && /opt/ncis_kve/.venv/bin/python manage.py backup_system --output /var/backups/ncis-kve --keep 14 >> /var/log/ncis-kve-backup.log 2>&1
```

Переменные окружения (включая `DJANGO_DB_PATH`, `DJANGO_MEDIA_ROOT`) должны быть доступны cron-процессу; проще запускать через systemd timer с `EnvironmentFile=/etc/ncis-kve.env`.

Пример `ncis-kve-backup.service`:

```ini
[Unit]
Description=NCIS-KVE backup
After=network.target

[Service]
Type=oneshot
User=ncis
Group=ncis
WorkingDirectory=/opt/ncis_kve
EnvironmentFile=/etc/ncis-kve.env
ExecStart=/opt/ncis_kve/.venv/bin/python manage.py backup_system --output /var/backups/ncis-kve --keep 14
```

и `ncis-kve-backup.timer`:

```ini
[Unit]
Description=Daily NCIS-KVE backup

[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true

[Install]
WantedBy=timers.target
```

## Безопасность копий

- Архивы содержат персональные данные, документы и медиа: ограничьте права (`chmod 750` на каталог, `chmod 640` на архивы, владелец `ncis` или `root`).
- Храните копии вне веб-корня и желательно вне сервера (шифрованный носитель/защищённое хранилище).
- Не размещайте `backups/` в `MEDIA_ROOT` или `STATIC_ROOT`.
- Периодически проверяйте восстановление на тестовом стенде: архив без успешной проверки восстановления не считается надёжной копией.
