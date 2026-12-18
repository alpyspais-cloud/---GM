# Модели и связи базы данных

## accounts

### Organization

Экспертная организация: название, уникальный БИН, адрес, телефон, электронная почта, дата создания.

### UserProfile

Связь `OneToOne` со стандартной моделью `User` (`related_name='profile'`). Хранит организацию (`SET_NULL`), роль (`operator`, `org_admin`, `manager`, `expert`, `executor`, `director`, `customer`, `auditor`, `support`), телефон и `iin` (личный ИИН для входа через ЭЦП; заполняется при регистрации физлица, может задаваться администратором).

## counterparties

### Counterparty

Общая запись контрагента: тип лица (`physical` / `legal`), ФИО или наименование, уникальный ИИН/БИН, телефон, email, адрес, юридический адрес, представитель, признак активности, даты создания/обновления.

### Customer

Связь `OneToOne` с `Counterparty` и необязательная связь с `User` (`related_name='customer_profile'`).

### Executor

Связь `OneToOne` с `Counterparty`, необязательная связь с `User` (`related_name='executor_profile'`), описание, а также `ManyToMany` со специализациями.

### ExecutorSpecialization

Справочник специализаций исполнителя: название, описание, активность.

## applications

### Application

Заявка: уникальный автоматический `registration_number`, заказчик, исполнитель (необязательно), название, описание, тип услуги, объект и адрес, желаемый срок, статус (`draft`, `submitted`, `review`, `waiting_contract`, `contract_signed`, `in_progress`, `acceptance`, `completed`, `rejected`, `cancelled`), комментарий, автор, организация, связанные проект и экспертное дело, даты. Допустимые переходы статусов ограничены в `ALLOWED_TRANSITIONS`.

### ApplicationStatusHistory

История смены статусов заявки: старая/новая статус, пользователь, описание, дата.

### ApplicationEvent

Журнал событий заявки: пользователь, действие, описание, дата.

### ApplicationComment

Комментарий к заявке.

### Conversation / Message / MessageAttachment

Чат заявки: беседа (`OneToOne` с заявкой), сообщения (автор, текст, `read_at`) и вложения (файл, исходное имя, MIME-тип, размер). Вложения ограничены 25 МБ, проверяются расширение, MIME-тип и сигнатура файла.

## contracts

### Contract

Договор: уникальный `registration_number`, связь `OneToOne` с заявкой (`related_name='contract'`), заказчик, исполнитель, дата заключения, сроки, предмет, описание работ, сумма, валюта, срок выполнения, дополнительные условия, статус (`draft`, `prepared`, `review`, `changes_required`, `awaiting_customer`, `awaiting_executor`, `signed`, `active`, `completed`, `terminated`, `rejected`), автор.

### ContractStatusHistory

История статусов договора: старый/новый статус, пользователь, описание.

### ContractVersion

Версия договора: номер, кто изменил, причина, снимок (`snapshot`, `snapshot_text`).

### ContractSignature

Подпись стороны договора (`side`: `customer` / `executor`): подписант, статус (`not_signed`, `awaiting_ecp`, `signed`, `verification_error`), даты запроса и подтверждения, внешний идентификатор операции, субъект сертификата, текст ошибки проверки. Уникальна для пары договор–сторона.

## workflows

### WorkExecution

Выполнение работ по договору: уникальный `registration_number`, заявка, договор, заказчик, исполнитель, название, описание, даты начала/планового и фактического окончания, статус (`waiting`, `in_progress`, `paused`, `review`, `sent`, `accepted`, `completed`), прогресс (0–100%), ответственный.

### WorkExecutionEvent

Журнал событий выполнения работ.

### WorkExecutionAttachment

Вложения к выполнению работ.

### WorkCompletionAct (АВР)

Акт выполненных работ: уникальный `registration_number`, выполнение, заявка, договор, заказчик, исполнитель, дата формирования, дата работ, описание, сумма, комментарий, статус (`draft`, `formed`, `review`, `changes_required`, `awaiting_customer`, `awaiting_executor`, `awaiting_ecp`, `signed`, `completed`, `rejected`), сформированный документ, даты подписания заказчиком и исполнителем. Для статуса `signed` обязательны обе подписи.

## support

### SupportTicket

Обращение в техподдержку: уникальный `registration_number`, название, описание, автор, ответственный, категория, приоритет, статус (`new`, `open`, `in_progress`, `waiting`, `resolved`, `closed`), срок, даты создания/обновления/закрытия.

### SupportTicketEvent

Журнал действий по обращению.

### SupportMessage / SupportAttachment

Сообщения чата обращения (автор, текст, `read_at`) и вложения с теми же правилами проверки, что и в чате заявки.

## documents

### Document

Документ: название, уникальный номер, тип, описание, файл, связи с проектом, экспертным делом, заявкой, договором, выполнением работ, АВР, заключением, а также generic-связь (`content_type`, `object_id`), статус, версия, результат проверки подписи, автор загрузки.

### Conclusion

Экспертное заключение: уникальный номер, проект, дело (`OneToOne`), результат рассмотрения, итоговый вывод, статус, автор.

### DocumentStatusHistory

История статусов документа или заключения.

### DocumentTemplate

Шаблон документа: тип (`application`, `contract`, `completion_act`, `letter`, `conclusion`), название, содержимое с переменными, список переменных, активность.

### DocumentVersion

Версия сформированного документа: номер, файл, автор, причина, SHA-256.

### DocumentSignature

Помимо подписания объекта хранит операции подписания вложенных файлов: `attachment` (FK на `EDSAttachment`, `NULL` для обычных подписей), `document_hash` = SHA-256 содержимого файла, `signature_data` = CMS в base64. Подпись файла не меняет статус объекта.

Операция подписания ЭЦП: generic-связь с объектом (`Contract`, `WorkCompletionAct`, `Document`, `Conclusion`), подписант, версия и хеш документа, статус (`not_required`, `awaiting`, `started`, `signed`, `check_error`, `rejected`, `repeat_required`), даты, данные сертификата, результат и причина ошибки проверки, одноразовый `nonce`, признак использования.

### SignatureAuditLog

Журнал действий по операциям подписания.

### EDSAttachment

Файл стороны в блоке ЭЦП: generic-связь с объектом (`Contract`, `WorkCompletionAct`, `Document`, `Conclusion`), сторона (`customer`, `executor`, `owner`), автор (`uploaded_by`), файл (UUID-имя в `eds_attachments/`), исходное имя `original_name`, комментарий, размер, SHA-256, необязательная связь с операцией `DocumentSignature` (`signature` — последняя операция подписания объекта при загрузке, после успешной проверки — операция подписания самого файла). Файлы отдаются только через защищённое представление `/eds/attachments/<pk>/download/`, файл подписи — через `/eds/signature/<pk>/download/`.

### EDSAuthChallenge

Одноразовый challenge для входа по ЭЦП: пользователь, nonce, `challenge_hash`, ИИН/БИН сертификата (`certificate_iin_bin`), статус (`check_unavailable`, `check_error`, `rejected`, `verified`, `expired`), подпись, результат проверки, срок действия (5 минут), признак использования. Сессия создаётся только после `verified` и совпадения ИИН/БИН с учётной записью.

## core

### Notification

Уведомление пользователя: заголовок, текст, тип, имя маршрута и идентификатор объекта для перехода, ключ дедупликации, статус прочтения.

## projects

### Project

Проект: UUID, уникальный номер `number` (автоматически `П-ГГГГ-0001`, редактируется только системой), название, объект, заказчик, проектировщик, местоположение, организация, автор, этап, статус, описание.

## expertise

### ExpertiseCase

Экспертное дело: `OneToOne` с проектом, руководитель, статус, срок, описание.

### ExpertAssignment

Назначение эксперта на раздел дела: уникально для комбинации дело–эксперт–раздел; хранит статус, срок, конфликт интересов.

### Remark / RemarkResponse

Замечание эксперта (заголовок, описание, нормативное основание, категория, ссылка на документ, статус) и ответы на него.

### ActionLog

Generic-журнал действий пользователя.
