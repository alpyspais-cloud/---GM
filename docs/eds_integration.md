# Интеграция ЭЦП РК

## Текущее состояние

Проект содержит рабочий каркас подписания документов через NCALayer и проверки подписи внешним официальным verifier НУЦ РК:

- `documents/eds.py` — подготовка операции (nonce, хеш канонизированного представления объекта), проверка права подписи, вызов внешнего verifier, применение подтверждённой подписи к договору/АВР/документу/заключению.
- `documents/views.py` — `/eds/prepare/`, `/eds/verify/`, `/eds/history/<type>/<id>/`, `/eds/auth/challenge/`, `/eds/auth/verify/`.
- `static/js/main.js` — клиентский вызов локального NCALayer (WebSocket) по кнопкам `.eds-sign-button`.

Криптографическая проверка подписи **не считается реализованной**, пока не настроен официальный SDK/HTTP-verifier НУЦ РК. Без переменной `NCU_SIGNATURE_VERIFIER_URL` backend всегда возвращает `check_error`/«недоступно» и никогда не устанавливает статус «Подписан».

## Установка NCALayer

1. Установите официальное приложение NCALayer по инструкции НУЦ РК: https://help.pki.gov.kz/ru/ncalayer/ustanovka/
2. Запустите NCALayer и проверьте подключение официального криптопровайдера НУЦ РК.
3. Используйте только актуальный модуль `kz.gov.pki.knca.basics`.
4. Устаревшие JavaScript-методы не используются в рабочем коде.

Официальный портал разработчиков: https://pki.gov.kz/ru/developers/

## Взаимодействие браузера с NCALayer

1. Пользователь нажимает «Подписать ЭЦП» в карточке договора, АВР, документа или заключения.
2. JavaScript отправляет POST на `/eds/prepare/` с типом и идентификатором объекта. Backend проверяет право подписи (`can_sign`), создаёт `DocumentSignature` со статусом `awaiting`, nonce и SHA-256 хешем документа и возвращает `operation_id`, `data_to_sign` (base64), `format: 'cms'`, имя подписанта.
3. JavaScript подключается к NCALayer по WebSocket `ws://127.0.0.1:13579` (таймаут подключения 3 с) и отправляет запрос:

```json
{
  "module": "kz.gov.pki.knca.basics",
  "method": "sign",
  "args": {
    "allowedStorages": null,
    "format": "cms",
    "data": "<base64>",
    "signingParams": {"decode": true, "encapsulate": false, "digested": false},
    "signerParams": {"extKeyUsageOids": []},
    "locale": "ru"
  }
}
```

4. Ответ NCALayer: `{"status": true, "body": {"result": "<base64 CMS>"}, "code": ..., "message": ...}`. Таймаут ожидания ответа — 180 с.
5. Если NCALayer недоступен, пользователь отменил выбор сертификата (`status: false`) или ответ не содержит `body.result`, клиент отправляет POST `/eds/verify/` с пустой подписью — операция получает статус `rejected`, статус документа не меняется.
6. При успешном получении подписи клиент отправляет POST `/eds/verify/` с `operation_id`, `signature` и `certificate: '{}'`.
7. Backend запрещает повторное использование nonce и операции, затем передаёт подпись внешнему verifier.
8. Статус `Подписан` устанавливается только при совпадении `verified: true`, `nonce` и `document_hash`.

## Сценарий подписания договора

1. Менеджер создаёт договор из заявки (`draft`), при необходимости редактирует (создаётся `ContractVersion`), переводит в `prepared` → `review` и передаёт заказчику.
2. Заказчик согласует (`review → awaiting_customer`) или возвращает на изменения.
3. Заказчик подписывает договор (`awaiting_customer`): после подтверждения подписи `ContractSignature` стороны `customer` получает статус `signed` и `verified_at`, договор переходит в `awaiting_executor`.
4. Исполнитель подписывает договор (`awaiting_executor`): после подтверждения договор переходит в `signed`, заявка — в `contract_signed`, стороны получают уведомления.
5. При ошибке проверки подписи договор остаётся в прежнем статусе; `ContractSignature` получает статус `verification_error` и текст ошибки (`mark_verification_error`). Повторная попытка возможна после устранения причины.

## Сценарий подписания АВР

1. АВР формируется по выполнению работ; заказчик принимает акт (`customer_accept`: `formed`/`review` → `awaiting_customer`).
2. Заказчик подписывает АВР: после подтверждения выставляется `customer_signed_at`, статус `awaiting_executor`.
3. Исполнитель подписывает АВР: выставляется `executor_signed_at`, статус `signed`.
4. Менеджер завершает выполнение (`complete`) после статуса `accepted` и завершённого АВР; выполнение и заявка закрываются (`completed`).
5. Ошибка проверки фиксируется событием выполнения «Ошибка проверки ЭЦП», статус АВР не меняется.

## Серверная проверка (verifier)

Настройте переменную окружения:

```bash
export NCU_SIGNATURE_VERIFIER_URL='https://internal-official-verifier.example/verify'
```

Backend отправляет POST JSON:

```json
{
  "document_hash": "<sha256 hex>",
  "document_version": 1,
  "nonce": "<одноразовый nonce>",
  "signature": "<base64 CMS>",
  "certificate": {}
}
```

Verifier обязан вернуть JSON:

```json
{
  "verified": true,
  "nonce": "<тот же nonce>",
  "document_hash": "<тот же sha256>",
  "reason": "причина отказа (если verified=false)",
  "certificate": {"subject": "...", "iin_bin": "123456789012", "serial": "..."}
}
```

Проверка считается успешной только при `verified is True`, совпадении `nonce` и `document_hash`. Поля `certificate.subject`, `certificate.iin_bin` (или `bin`) и `certificate.serial` сохраняются в операции и переносятся в `ContractSignature.certificate_subject`.

При сетевой ошибке, таймауте (15 с) или некорректном JSON операция получает статус `check_error` с причиной; статус документа не меняется.

## Вход через ЭЦП (NCALayer)

На странице `/login/` есть блок «Войти через ЭЦП (NCALayer)»: поле «Логин или ИИН/БИН (необязательно)», кнопка «Подписать и войти» и область статуса. Если поле оставить пустым, выполняется прямой вход по сертификату: учётная запись определяется по ИИН/БИН владельца после проверки подписи.

### Последовательность

1. `POST /eds/auth/challenge/` (`identifier` — логин или 12-значный ИИН/БИН; можно передать пустое значение).
   - Если `identifier` задан, пользователь ищется по логину (`username`), ИИН/БИН контрагента (`Counterparty` → `Customer.user`/`Executor.user`) или `UserProfile.iin`. Неизвестный идентификатор — 404.
   - Для найденной учётной записи должен быть настроен хотя бы один идентификатор: `UserProfile.iin`, ИИН/БИН привязанного контрагента, а для ролей `director`/`org_admin` — БИН организации. Иначе возвращается 400 с понятной причиной.
   - Если `identifier` пустой, challenge создаётся без пользователя (`user=None`) — это прямой вход по сертификату.
   - Создаётся `EDSAuthChallenge`: случайный `nonce`, SHA-256 хеш материала `ncis-kve-eds-auth|<nonce>|<user_id или 0>|<expires_at>`, срок действия 5 минут.
   - Ответ JSON: `challenge_id`, `nonce`, `document_hash`, `data_to_sign` (base64 материала для подписи), `format: "cms"`, `expires_at`.
2. JavaScript подключается к NCALayer (`ws://127.0.0.1:13579`) и подписывает `data_to_sign` тем же запросом `kz.gov.pki.knca.basics` / `sign` / `cms`, что и при подписании документов. Если NCALayer недоступен или пользователь отменил выбор — клиент отправляет `/eds/auth/verify/` с пустой подписью, вход не выполняется.
3. `POST /eds/auth/verify/` (`challenge_id`, `signature`, `certificate`, необязательный `next`).
   - Challenge должен существовать, быть неиспользованным и неистёкшим; после запроса он помечается `consumed = True` (повторная попытка — 400).
   - Backend отправляет внешнему verifier `NCU_SIGNATURE_VERIFIER_URL` POST JSON:

```json
{
  "purpose": "authentication",
  "document_hash": "<sha256 challenge_hash>",
  "document_version": 1,
  "nonce": "<nonce challenge>",
  "signature": "<base64 CMS>",
  "certificate": {}
}
```

   - Verifier обязан вернуть JSON с `verified: true`, совпадающими `nonce` и `document_hash`, а также `certificate.iin_bin` (допускаются `certificate.bin`, `certificate.iin` или те же поля на верхнем уровне ответа).
   - Если challenge создан без пользователя, по ИИН/БИН сертификата ищется активная учётная запись (`resolve_user_by_auth_identifier`: контрагент → `Customer.user`/`Executor.user`, затем `UserProfile.iin`, затем единственный `director`/`org_admin` организации с таким БИН). Если запись не найдена — отказ «Сертификат ЭЦП не привязан ни к одной активной учётной записи».
   - Дополнительно ИИН/БИН владельца сертификата должен входить в набор идентификаторов пользователя (`get_user_auth_identifiers`): `UserProfile.iin`, ИИН/БИН контрагента, БИН организации для `director`/`org_admin`. Чужой сертификат или отсутствие ИИН/БИН в ответе verifier отклоняются.
   - Только при всех условиях вызывается `django.contrib.auth.login`; возвращается `authenticated: true` и безопасный `redirect_url` (`next` проверяется через `url_has_allowed_host_and_scheme`, иначе `/dashboard/`).
   - Без `NCU_SIGNATURE_VERIFIER_URL`: статус challenge `check_unavailable`, ответ `authenticated: false, available: false`, сессия не создаётся. Ошибка сети/таймаут/некорректный JSON: `check_error`, также без входа. Отказ verifier или несовпадение ИИН: `rejected`.

### Статусы `EDSAuthChallenge`

`check_unavailable` — verifier не настроен; `check_error` — ошибка вызова verifier; `rejected` — подпись не подтверждена, отменена, истекла или не совпал ИИН/БИН; `verified` — вход подтверждён; `expired` — истёк срок действия.

### Тестирование

В тестах (`documents/tests.py::EDSAuthLoginTests`) HTTP-вызов подменяется mock-объектом (`unittest.mock.patch('urllib.request.urlopen')`). Проверяются: элементы страницы входа, успешный вход по ИИН и по логину/`UserProfile.iin`, прямой вход без идентификатора по ИИН сертификата, отказ для сертификата, не привязанного ни к одной учётной записи, неверный `nonce`, чужой ИИН сертификата, отсутствие ИИН в ответе verifier, отсутствие verifier, отмена подписи, повторное использование challenge, неизвестный идентификатор, отсутствие настроенного ИИН, истечение срока, сетевая ошибка. Для реальной эксплуатации необходим настоящий официальный verifier НУЦ РК.

## Файлы сторон (вложения ЭЦП)

В блоке ЭЦП на страницах договора, АВР, документа и заключения выводится раздел «Файлы сторон (ЭЦП)» (`documents.EDSAttachment`, шаблон `templates/documents/_eds_attachments.html`).

- **Стороны:** для договора и АВР — `customer` («Заказчик») и `executor` («Исполнитель»); для документа и заключения — `owner` («Владелец документа»: загрузивший документ, роли `operator`/`org_admin`/`manager`); системный администратор может приложить файл как владелец. Сторона определяется на сервере (`get_eds_attachment_side`), а не берётся из формы.
- **Форма:** `POST /eds/attachments/upload/` (`multipart/form-data`: `target_type` ∈ `contract`/`act`/`document`/`conclusion`, `target_id`, `file`, необязательный `comment`). Доступна только пользователю с допустимой стороной; чужой пользователь получает 403.
- **Проверка файла:** `EDSAttachment.clean()` → `core.upload_security.validate_uploaded_file`: PDF/DOC/DOCX/XLS/XLSX/TXT/JPG/JPEG/PNG, до 25 МБ, проверка MIME и сигнатуры (`%PDF-`, `PK`, OLE, JPEG/PNG). Ошибка возвращается сообщением, запись не создаётся.
- **Хранение:** файл сохраняется в `MEDIA_ROOT/eds_attachments/<uuid><ext>`, исходное имя — в `original_name`; вычисляются `size` и `sha256`; если у автора уже есть операция `DocumentSignature` по этому объекту, она привязывается к файлу (`signature`).
- **Скачивание:** `GET /eds/attachments/<pk>/download/` — только автору, оператору или пользователю, которому доступен объект (`can_view_eds_target` / права документа); иначе 403, без входа — 302 на `/login/`.
- **Удаление:** `POST /eds/attachments/<pk>/delete/` — автору файла или оператору; файл удаляется из хранилища, запись — из БД.
- **Отображение:** в блоке видны сторона, имя файла, автор, дата, размер, первые символы SHA-256, комментарий и связанная подпись.

### Подписание вложенного файла

Автор загруженного файла (заказчик, исполнитель или владелец) может подписать именно этот файл через NCALayer кнопкой «Подписать файл ЭЦП»:

- **Подготовка:** `POST /eds/prepare/` с `target_type`, `target_id` и `attachment_id`. Сервер проверяет, что вложение относится к объекту (`attachment_belongs_to_target`), а пользователь — его автор (`create_attachment_signature_challenge`), пересчитывает SHA-256 файла, создаёт `DocumentSignature` со статусом `awaiting`, `attachment` = вложение, `document_hash` = SHA-256 содержимого файла, `document_version = 1`. Повторное подписание уже подписанного файла отклоняется (403).
- **Данные для подписи:** `data_to_sign` — base64 содержимого файла; NCALayer формирует CMS (`format: cms`).
- **Проверка:** `POST /eds/verify/` с `operation_id`, `signature`, `certificate`. Перед вызовом verifier сервер заново считает SHA-256 файла на диске; при расхождении операция получает `repeat_required` («Файл изменён после формирования операции подписания»), подпись не применяется. Внешний verifier получает те же поля (`document_hash` = SHA-256 файла, `document_version`, `nonce`, `signature`, `certificate`); успех возможен только при `verified: true`, совпадении `nonce` и `document_hash`.
- **Результат:** при успехе `apply_verified_file_signature` обновляет только `EDSAttachment.signature` (ссылка на подписанную операцию) и не вызывает `apply_verified_signature`: статус договора/АВР/документа/заключения и подписи сторон не меняются. При отказе/недоступности verifier статус объекта и `mark_verification_error` не затрагиваются, ошибка остаётся на операции и отображается в карточке.
- **Файл подписи:** `GET /eds/signature/<pk>/download/` отдаёт декодированный CMS (`application/pkcs7-signature`, `signature-<pk>.sig`) автору, оператору или пользователю с правом просмотра объекта; чужой — 403, аноним — редирект на `/login/`. Если проверка не прошла, операция всё равно доступна автору/участникам для диагностики.
- **Отображение:** в блоке вложения показываются статус «Файл подписан ЭЦП», дата, субъект сертификата, ссылка скачивания `.sig` либо ошибка последней попытки; кнопка подписи видна только автору и исчезает после успешного подтверждения.

Тесты: `documents/tests.py::EDSAttachmentTests` (загрузка заказчиком и исполнителем, владельцем документа/заключения, запрет чужим, недопустимые файлы, скачивание/удаление, привязка к операции подписания; подписание файла с mock-verifier, запрет подписи чужого файла, отказ/недоступность verifier без смены статуса объекта, подмена файла после подготовки, скачивание `.sig` и права доступа).

## Ограничения

- Доступность NCALayer проверяется браузером; при недоступном WebSocket пользователь видит понятное сообщение об ошибке.
- Официальная криптографическая проверка требует SDK/внешнего verifier НУЦ РК.
- Сертификаты тестового и боевого окружения отличаются.
- Проверка отзыва требует официальный CRL/Delta CRL или OCSP НУЦ РК (на стороне verifier).
- Закрытые ключи и пароли на сервере не хранятся.
