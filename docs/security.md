# Безопасность НЦИС-КВЭ

Документ описывает реализованные механизмы защиты, настройки production-окружения и известные ограничения.

## 1. Секреты и конфигурация

- `SECRET_KEY` не хранится в исходном коде. При `DJANGO_DEBUG=0` переменная `DJANGO_SECRET_KEY` обязательна (иначе приложение не стартует). В режиме разработки ключ генерируется один раз и сохраняется в `.secret_key` с правами `600`; файл добавлен в `.gitignore`.
- Пароли БД/почты и URL verifier передаются только через переменные окружения (`.env.example` — шаблон без реальных секретов).
- `DEBUG` по умолчанию `True` только для локального запуска; в production задайте `DJANGO_DEBUG=0`.
- `ALLOWED_HOSTS` и `CSRF_TRUSTED_ORIGINS` задаются через `DJANGO_ALLOWED_HOSTS` и `DJANGO_CSRF_TRUSTED_ORIGINS`.

## 2. Аутентификация и регистрация

- Штатная сессионная аутентификация Django, пароли хранятся только в виде хешей (PBKDF2), проверяются валидаторы Django (длина, сходство с логином/email, распространённые и числовые пароли).
- Публичная самостоятельная регистрация `/register/` (`accounts/forms.py::RegistrationForm`) разрешает только роли `customer` и `executor`. Роль `operator`, `org_admin`, `manager`, `expert`, `director`, `auditor`, `support` через регистрацию получить нельзя — такие аккаунты создаёт администратор.
- Регистрация проверяет уникальность логина и email, 12-значный ИИН/БИН, обязательные ФИО/наименование по типу лица, создаёт согласованные `User`, `UserProfile`, `Counterparty` и `Customer`/`Executor`.
- Вход через ЭЦП (`/login/` → «Войти через ЭЦП (NCALayer)»):
  1. `POST /eds/auth/challenge/` с логином или ИИН/БИН (либо с пустым идентификатором для прямого входа по сертификату) создаёт `EDSAuthChallenge` со случайным `nonce`, SHA-256 хешем материала и сроком 5 минут. Для явно указанной учётной записи должен быть настроен ИИН/БИН (профиль `UserProfile.iin`, ИИН/БИН контрагента, БИН организации для `director`/`org_admin`).
  2. Браузер подписывает материал через локальный NCALayer (CMS).
  3. `POST /eds/auth/verify/` помечает challenge использованным, передаёт подпись внешнему verifier (`NCU_SIGNATURE_VERIFIER_URL`) и принимает только ответ с `verified: true`, совпадающими `nonce` и `document_hash`.
  4. Если идентификатор не вводился, учётная запись ищется по ИИН/БИН сертификата (контрагент → пользователь, `UserProfile.iin`, единственный `director`/`org_admin` организации). Дополнительно ИИН/БИН владельца сертификата из ответа verifier должен совпадать с ИИН/БИН учётной записи. Чужой/неподтверждённый/непривязанный сертификат вход не выполняет.
  5. Только после этого вызывается `django.contrib.auth.login`; редирект — на `next` (с проверкой `url_has_allowed_host_and_scheme`) или на `/dashboard/`.
- Без `NCU_SIGNATURE_VERIFIER_URL` challenge получает статус `check_unavailable`, сессия не создаётся. Ошибка сети/таймаут verifier — `check_error`, также без входа.
- Challenge одноразовый: повторная попытка возвращает 400; просроченный — 400. Отмена подписания (пустая подпись) фиксируется как `rejected`.

## 3. Авторизация
- Все права проверяются на сервере в представлениях; шаблоны лишь скрывают недоступные кнопки. Основные проверки: `core/views.py` (`is_operator`, `is_manager_role`, `scoped_*`), `documents/views.py`, `contracts/views.py`, `workflows/views.py`, `applications/views.py`, `support/views.py`.
- Доступ к чужим заявкам, договорам, выполнениям, АВР, документам, заключениям, чатам, вложениям и истории ЭЦП возвращает 403 (`PermissionDenied`).
- Роли и область видимости описаны в [`roles.md`](roles.md). Общий поиск фильтрует результаты по правам; ИИН/БИН скрываются от ролей без доступа к персональным данным.
- Загрузки и скачивания: пользовательские файлы отдаются только через представления с проверкой прав (`/documents/<pk>/download/`, `/chat/attachments/<pk>/download/`, `/work-executions/attachments/<pk>/download/`, `/support/attachments/<pk>/download/` и т. п.). Прямая раздача `MEDIA_ROOT` через nginx запрещена (см. `deploy/nginx.conf.example`, `location /media/ { return 404; }`), в Django `DEBUG` файлы из `MEDIA_ROOT` также не раздаются.

## 4. Загрузка файлов

- `core/upload_security.py` проверяет: размер, расширение, MIME-тип (по расширению и заявленному браузером) и сигнатуру (магические байты): `%PDF-`, OLE `D0 CF 11 E0`, ZIP `PK` для DOCX/XLSX, JPEG `FF D8 FF`, PNG `89 50 4E 47`.
- Документы (`Document`): до 10 МБ, PDF/DOC/DOCX/XLS/XLSX/JPG/JPEG/PNG — через `core.upload_security.validate_uploaded_file`.
- Файлы сторон в блоке ЭЦП (`EDSAttachment`): до 25 МБ, PDF/DOC/DOCX/XLS/XLSX/TXT/JPG/JPEG/PNG — через `core.upload_security.validate_uploaded_file`; сторона определяется на сервере, файл хранится с UUID-именем и SHA-256, скачивание — только участникам/уполномоченным ролям, удаление — автору или оператору. Подписать файл может только его автор; перед проверкой SHA-256 файла пересчитывается (подмена после подготовки операции отклоняется), успех фиксируется только после `verified: true` внешнего verifier. Скачивание файла подписи `.sig` — автору, оператору или пользователю с правом просмотра объекта.
- Результаты выполнения работ (`WorkExecutionAttachment`, форма `WorkExecutionAttachmentForm`): до 25 МБ, PDF/DOC/DOCX/XLS/XLSX/TXT/JPG/JPEG/PNG — через `core.upload_security.validate_uploaded_file`.
- Вложения чатов и техподдержки (`MessageAttachment`, `SupportAttachment`): до 25 МБ, изображения (JPG/PNG/GIF/WebP), видео (MP4/WebM) и документы (PDF/DOC/DOCX/XLS/XLSX/TXT); размер, расширение, MIME-тип и сигнатура проверяются в `clean()` соответствующих моделей по тем же принципам.
- `DATA_UPLOAD_MAX_MEMORY_SIZE = 30 МБ`; nginx `client_max_body_size 30m`.
- Файлы сохраняются с случайным UUID-префиксом имени; права файлов `0o640`.
- Ограничение: антивирусное сканирование и проверка макросов не выполняются.

## 5. ЭЦП и целостность

- Для каждого подписываемого объекта (`Contract`, `WorkCompletionAct`, `Document`, `Conclusion`) формируется канонизированное представление, его SHA-256 хеш и версия.
- `DocumentSignature` привязана к подписанту; `/eds/verify/` проверяет владельца операции и запрещает повторное использование (`consumed`).
- Перед проверкой сверяется актуальность хеша и версии объекта; при изменении документа после подготовки операции выставляется `repeat_required`.
- Статус «Подписан»/`ContractSignature.signed`/`WorkCompletionAct` выставляется только после `verified is True`, совпадения `nonce` и `document_hash` от внешнего verifier. Ошибки и попытки фиксируются в `SignatureAuditLog` и истории статусов.
- Закрытые ключи ЭЦП и пароли сертификатов на сервере не хранятся и не передаются.
- Ограничение: юридическая значимость обеспечивается только официальным verifier НУЦ РК и корректной настройкой NCALayer; встроенной криптографии в проекте нет. См. [`eds_integration.md`](eds_integration.md).

## 6. Веб-защита

- CSRF: все POST-формы и fetch-запросы используют CSRF-токен (`{% csrf_token %}` / `X-CSRFToken`).
- XSS: шаблоны Django экранируют вывод по умолчанию; JS-вставки в чате/поиске используют `textContent`/экранирование. Пользовательский HTML не исполняется.
- SQL-инъекции: доступ к БД только через ORM/параметризованные запросы.
- Кликджекинг: `X_FRAME_OPTIONS = 'DENY'`; `SECURE_CONTENT_TYPE_NOSNIFF = True`; `SECURE_REFERRER_POLICY = 'same-origin'`.
- Cookies: `SESSION_COOKIE_HTTPONLY`, `CSRF_COOKIE_HTTPONLY`, `SameSite=Lax`; при `DJANGO_HTTPS=1` — `Secure`, `SECURE_SSL_REDIRECT`, HSTS (`DJANGO_HSTS_SECONDS`), доверие `X-Forwarded-Proto` от прокси.
- Шаблоны ошибок `templates/403.html`, `404.html`, `500.html` не раскрывают внутренние детали; `django.request` логируется на уровне ERROR.
- Пароль в логи не пишется; в `LOGGING` выводятся только стандартные сообщения Django и приложений.

## 7. Резервное копирование и эксплуатация

- Резервные копии создаются командой `backup_system` (см. [`backup.md`](backup.md)); архивы содержат БД и `media/`, поэтому их нужно хранить с ограниченным доступом и шифровать при выносе с сервера.
- Production-развёртывание: gunicorn + nginx + systemd, `DJANGO_DEBUG=0`, HTTPS, отдельный системный пользователь (см. [`deployment.md`](deployment.md)).
- Регулярно обновляйте зависимости из `requirements.txt` и проверяйте `manage.py check --deploy` (при заданных production-переменных).

## 8. Известные ограничения

- Нет двухфакторной аутентификации помимо ЭЦП, ограничения числа попыток входа на уровне приложения (рекомендуется rate limiting на nginx), CAPTCHA и блокировки после серии неудачных попыток.
- Нет централизованного SIEM/аудита и антивируса; журналы приложений пишутся в stdout/journald.
- SQLite подходит для одного узла и умеренной нагрузки; при масштабировании требуется СУБД (PostgreSQL) и пересмотр настроек.
- Полный перечень ограничений — в [`limitations.md`](limitations.md).
