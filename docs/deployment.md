# Развёртывание НЦИС-КВЭ

Документ описывает подготовку production-окружения: gunicorn + nginx + systemd, HTTPS, статику, медиа, БД и резервное копирование. Примеры конфигураций лежат в каталоге `deploy/`.

## 1. Требования

- Linux-сервер (Ubuntu/Debian или аналог), Python 3.12, `python3-venv`, nginx, SQLite 3 (входит в Python).
- Доменное имя и TLS-сертификат (например, Let's Encrypt).
- Системный пользователь `ncis` без права входа в shell.
- Каталоги:
  - `/opt/ncis_kve` — код и `.venv`;
  - `/var/lib/ncis-kve` — БД и `media` (владелец `ncis`);
  - `/var/backups/ncis-kve` — резервные копии (владелец `ncis` или `root`);
  - `/etc/ncis-kve.env` — переменные окружения (владелец `root:ncis`, права `640`).

```bash
sudo useradd --system --home /opt/ncis_kve --shell /usr/sbin/nologin ncis
sudo mkdir -p /opt/ncis_kve /var/lib/ncis-kve/media /var/backups/ncis-kve
sudo chown -R ncis:ncis /opt/ncis_kve /var/lib/ncis-kve /var/backups/ncis-kve
```

## 2. Установка зависимостей

```bash
cd /opt/ncis_kve
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

`requirements.txt`: Django 6.1.4, reportlab 5.1.3, openpyxl 3.1.5, python-docx 1.2.0, gunicorn 27.0.1, whitenoise 6.12.0.

## 3. Переменные окружения

```bash
sudo cp .env.example /etc/ncis-kve.env
sudo chown root:ncis /etc/ncis-kve.env
sudo chmod 640 /etc/ncis-kve.env
sudo editor /etc/ncis-kve.env
```

Обязательно задайте:

- `DJANGO_SECRET_KEY` — длинная случайная строка (например, `python -c "import secrets; print(secrets.token_urlsafe(64))"`); при `DJANGO_DEBUG=0` без неё приложение не запустится;
- `DJANGO_DEBUG=0`;
- `DJANGO_ALLOWED_HOSTS` — ваш домен;
- `DJANGO_CSRF_TRUSTED_ORIGINS=https://<домен>`;
- `DJANGO_HTTPS=1`;
- `DJANGO_DB_PATH=/var/lib/ncis-kve/db.sqlite3`;
- `DJANGO_MEDIA_ROOT=/var/lib/ncis-kve/media`;
- `DJANGO_STATIC_ROOT=/opt/ncis_kve/staticfiles`;
- при необходимости `NCU_SIGNATURE_VERIFIER_URL` (см. [`eds_integration.md`](eds_integration.md)) и параметры почты.

Файл `.env` Django автоматически не читает: переменные должны быть в окружении процесса (systemd `EnvironmentFile`, `set -a; . /etc/ncis-kve.env; set +a` для ручных команд).

## 4. Первичная инициализация

```bash
cd /opt/ncis_kve
set -a; . /etc/ncis-kve.env; set +a
.venv/bin/python manage.py check --deploy
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py createsuperuser
# при необходимости демо-данных (только для стенда/защиты):
# .venv/bin/python manage.py seed_demo
```

Примечание: `check --deploy` может предупреждать о HSTS/SSL, если запускать без production-переменных; с `DJANGO_HTTPS=1` и `DJANGO_DEBUG=0` предупреждения должны быть устранены.

## 5. Gunicorn

Конфигурация: `deploy/gunicorn.conf.py` (bind `127.0.0.1:8000`, 2 gthread-воркера по 2 потока, таймаут 60 с, логи в stdout/stderr).

Ручной запуск для проверки:

```bash
cd /opt/ncis_kve
set -a; . /etc/ncis-kve.env; set +a
.venv/bin/gunicorn -c deploy/gunicorn.conf.py config.wsgi:application
```

## 6. systemd

```bash
sudo cp deploy/ncis-kve.service.example /etc/systemd/system/ncis-kve.service
sudo systemctl daemon-reload
sudo systemctl enable --now ncis-kve
sudo systemctl status ncis-kve
journalctl -u ncis-kve -f
```

Юнит запускает gunicorn от `ncis`, читает `/etc/ncis-kve.env`, ограничивает запись каталогами `/var/lib/ncis-kve` и `/opt/ncis_kve/staticfiles`.

## 7. nginx и HTTPS

```bash
sudo cp deploy/nginx.conf.example /etc/nginx/sites-available/ncis-kve
sudo ln -s /etc/nginx/sites-available/ncis-kve /etc/nginx/sites-enabled/ncis-kve
sudo editor /etc/nginx/sites-available/ncis-kve   # домен, сертификаты, пути
sudo nginx -t && sudo systemctl reload nginx
```

Что настроено в примере:

- редирект HTTP → HTTPS;
- `client_max_body_size 30m` (согласовано с `DATA_UPLOAD_MAX_MEMORY_SIZE`);
- `/static/` отдаётся nginx из `STATIC_ROOT` с кешированием;
- `/media/` возвращает 404: все пользовательские файлы выдаются только через Django-представления с проверкой прав;
- проксирование на `127.0.0.1:8000` с `Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`;
- security-заголовки HSTS, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`.

Сертификаты можно получить через certbot; после получения поправьте пути в конфиге.

## 8. Резервное копирование

Настройте ежедневный запуск `backup_system` через cron или systemd timer (см. [`backup.md`](backup.md)):

```bash
sudo -u ncis env $(grep -v '^#' /etc/ncis-kve.env | xargs) \
  /opt/ncis_kve/.venv/bin/python /opt/ncis_kve/manage.py backup_system \
  --output /var/backups/ncis-kve --keep 14
```

## 9. Обновление приложения

```bash
cd /opt/ncis_kve
sudo -u ncis git pull            # или распаковка нового архива
sudo -u ncis .venv/bin/python -m pip install -r requirements.txt
sudo -u ncis env $(grep -v '^#' /etc/ncis-kve.env | xargs) .venv/bin/python manage.py migrate
sudo -u ncis env $(grep -v '^#' /etc/ncis-kve.env | xargs) .venv/bin/python manage.py collectstatic --noinput
sudo -u ncis env $(grep -v '^#' /etc/ncis-kve.env | xargs) .venv/bin/python manage.py check
sudo systemctl restart ncis-kve
```

Перед обновлением сделайте резервную копию. После обновления проверьте `/login/`, вход, скачивание документа/вложения и чат.

## 10. Проверка после развёртывания (чек-лист)

- [ ] `manage.py check` — без ошибок; `manage.py migrate --check` — нет неприменённых миграций.
- [ ] `curl -I https://<домен>/login/` возвращает 200, HTTP редиректит на HTTPS.
- [ ] Статика загружается (CSS/JS), `collectstatic` выполнен.
- [ ] Вход по паролю работает; регистрация `/register/` создаёт только `customer`/`executor`.
- [ ] При настроенном verifier вход через ЭЦП и подписание работают; без verifier честно показывают недоступность.
- [ ] Скачивание файла документа/вложения недоступно без входа (302 на `/login/`) и чужому пользователю (403); прямой URL `/media/...` возвращает 404.
- [ ] Ошибки 403/404 отображают кастомные страницы (при `DJANGO_DEBUG=0`).
- [ ] Резервная копия создаётся и восстанавливается на тестовом стенде.
- [ ] `journalctl -u ncis-kve` без ошибок; `DJANGO_LOG_LEVEL=INFO`.

## 11. Типовые проблемы

- **`ImproperlyConfigured: DJANGO_SECRET_KEY обязателен`** — не задана переменная окружения при `DJANGO_DEBUG=0`.
- **`DisallowedHost`** — домен не указан в `DJANGO_ALLOWED_HOSTS`.
- **CSRF-ошибка при HTTPS** — не задан `DJANGO_CSRF_TRUSTED_ORIGINS` с `https://`.
- **Статика 404** — не выполнен `collectstatic` или неверный путь в `location /static/`.
- **Файлы не сохраняются** — нет прав на `DJANGO_MEDIA_ROOT` у пользователя `ncis`.
- **Бесконечный HTTPS-редирект** — прокси не передаёт `X-Forwarded-Proto`, либо `DJANGO_HTTPS=1` используется без TLS-терминации.
- **SQLite `database is locked`** — уменьшите число воркеров или переходите на PostgreSQL; не запускайте тяжёлые операции одновременно с бэкапом.
