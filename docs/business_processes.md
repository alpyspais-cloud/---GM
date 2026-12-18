# Бизнес-процессы и статусные модели

Документ фиксирует жизненные циклы основных объектов и порядок действий ролей. Все переходы проверяются на сервере (`ALLOWED_TRANSITIONS` и представления), история изменений сохраняется в журналах событий.

## 1. Заявка (`applications.Application`)

Статусы:

`draft` (Черновик) → `submitted` (Отправлена) → `review` (На рассмотрении) → `waiting_contract` (Ожидает договора) → `contract_signed` (Договор подписан) → `in_progress` (В работе) → `acceptance` (Ожидает приёмки) → `completed` (Завершена).

Дополнительно: `rejected` (Отклонена), `cancelled` (Отменена).

Допустимые переходы:

| Из | В |
|---|---|
| `draft` | `submitted`, `cancelled` |
| `submitted` | `review`, `rejected`, `cancelled` |
| `review` | `waiting_contract`, `rejected`, `cancelled` |
| `waiting_contract` | `contract_signed`, `cancelled` |
| `contract_signed` | `in_progress`, `cancelled` |
| `in_progress` | `acceptance`, `cancelled` |
| `acceptance` | `completed`, `cancelled` |
| `completed`, `rejected`, `cancelled` | — |

Участники:

- **Заказчик** создаёт черновик (для своей записи `Customer`), редактирует свои черновики/отправленные заявки, отправляет (`submitted`), отменяет до начала работ, участвует в чате и приёмке.
- **Менеджер** (`manager`, `org_admin`, `operator`) ведёт заявку по этапам в пределах организации: рассматривает, отклоняет, назначает исполнителя, переводит в работу/приёмку/завершение.
- **Исполнитель** видит назначенные ему заявки, работы, договоры и АВР, ведёт выполнение.

События и история: `ApplicationStatusHistory`, `ApplicationEvent`; чат — `Conversation`/`Message`/`MessageAttachment`.

## 2. Договор (`contracts.Contract`)

Статусы:

`draft` (Черновик) → `prepared` (Подготовлен) → `review` (На согласовании) → `awaiting_customer` (Ожидает подписи заказчика) → `awaiting_executor` (Ожидает подписи исполнителя) → `signed` (Подписан сторонами) → `active` (Действует) → `completed` (Завершён).

Дополнительно: `changes_required` (Требует изменений), `terminated` (Расторгнут), `rejected` (Отклонён).

Допустимые переходы:

| Из | В |
|---|---|
| `draft` | `prepared`, `rejected` |
| `prepared` | `review`, `changes_required`, `rejected` |
| `review` | `changes_required`, `awaiting_customer`, `rejected` |
| `changes_required` | `prepared`, `rejected` |
| `awaiting_customer` | `awaiting_executor`, `changes_required`, `rejected` |
| `awaiting_executor` | `signed`, `changes_required`, `rejected` |
| `signed` | `active`, `terminated` |
| `active` | `completed`, `terminated` |
| `completed`, `terminated`, `rejected` | — |

Порядок работы:

1. Договор создаётся из заявки (одна заявка — один договор), заказчик и исполнитель берутся из заявки; номер присваивается автоматически.
2. Менеджер редактирует договор в `draft`/`prepared`/`changes_required`; каждое сохранение создаёт `ContractVersion` с причиной.
3. Согласование: заказчик согласует (`review → awaiting_customer`) или возвращает на изменения.
4. Подписание заказчиком (`awaiting_customer`): после подтверждения внешним verifier создаётся/обновляется `ContractSignature` стороны `customer`, договор переходит в `awaiting_executor`, сторона получает уведомление. На любом этапе заказчик и исполнитель могут прикрепить свои файлы в блоке «Файлы сторон (ЭЦП)» (`EDSAttachment`: сторона, автор, SHA-256, комментарий).
5. Подписание исполнителем (`awaiting_executor`): после подтверждения договор переходит в `signed`, заявка — в `contract_signed`, стороны уведомляются, можно создать выполнение работ.
6. Ошибка проверки подписи: договор остаётся в прежнем статусе; `ContractSignature` получает `verification_error` и причину; доступны повторные попытки и возврат на изменения.

Экспорт: PDF (`/contracts/<pk>/pdf/`) и DOCX (`/contracts/<pk>/docx/`), только для пользователей с правом просмотра.

## 3. Выполнение работ (`workflows.WorkExecution`)

Статусы:

`waiting` (Ожидает начала) → `in_progress` (В работе) → `paused` (Приостановлено) / `review` (На проверке) → `sent` (Передано заказчику) → `accepted` (Принято) → `completed` (Завершено).

| Из | В |
|---|---|
| `waiting` | `in_progress` |
| `in_progress` | `paused`, `review`, `sent` |
| `paused` | `in_progress`, `review` |
| `review` | `in_progress`, `sent` |
| `sent` | `accepted`, `in_progress` |
| `accepted` | `completed` |
| `completed` | — |

- Создаётся по подписанному договору (`signed`/`active`); заказчик и исполнитель наследуются из договора.
- Исполнитель ведёт прогресс (`0–100%`), события (`WorkExecutionEvent`), прикладывает результаты (`WorkExecutionAttachment`, до 25 МБ с проверкой файла).
- Заказчик принимает результат (`sent → accepted`) или возвращает в работу (`sent → in_progress`).
- Завершить выполнение (`accepted → completed`) можно при прогрессе `100%`, наличии даты окончания и подписанного АВР; заявка переводится в `completed`.

## 4. Акт выполненных работ (`workflows.WorkCompletionAct`)

Статусы:

`draft` (Черновик) → `formed` (Сформирован) → `review` (На проверке заказчика) / `changes_required` (Возвращён на доработку) → `awaiting_customer` (Ожидает подписи заказчика) → `awaiting_executor` (Ожидает подписи исполнителя) → `signed` (Подписан сторонами) → `completed` (Завершён).

Служебный статус `awaiting_ecp` (Ожидает интеграции ЭЦП) — устаревший/переходный, допустим только переход в `rejected`.

| Из | В |
|---|---|
| `draft` | `formed`, `rejected` |
| `formed` | `review`, `changes_required`, `awaiting_customer`, `awaiting_ecp`, `rejected` |
| `review` | `changes_required`, `awaiting_customer`, `awaiting_ecp`, `rejected` |
| `changes_required` | `draft`, `rejected` |
| `awaiting_customer` | `awaiting_executor`, `awaiting_ecp`, `changes_required`, `rejected` |
| `awaiting_executor` | `signed`, `awaiting_ecp`, `changes_required`, `rejected` |
| `awaiting_ecp` | `rejected` |
| `signed` | `completed` |
| `completed`, `rejected` | — |

Порядок:

1. АВР создаётся по выполнению в статусе `accepted` (или формируется из выполнения); номер автоматический.
2. Заказчик принимает акт (`customer_accept`: `formed`/`review → awaiting_customer`) или возвращает на доработку.
3. Стороны подписывают АВР через ЭЦП: заказчик (`awaiting_customer → awaiting_executor`), затем исполнитель (`awaiting_executor → signed`). После подтверждения выставляются `customer_signed_at`/`executor_signed_at`. Дополнительно каждая сторона может приложить свой файл в разделе «Файлы сторон (ЭЦП)».
4. Менеджер завершает акт (`signed → completed`).
5. Ошибка проверки подписи фиксируется событием выполнения «Ошибка проверки ЭЦП», статус акта не меняется.

Экспорт: PDF и DOCX; предварительный просмотр.

## 5. Экспертный процесс

1. Создаётся проект (`projects.Project`) в организации. Номер проекта (`П-ГГГГ-0001`) присваивается автоматически при первом сохранении и далее не меняется.
2. По проекту создаётся экспертное дело (`expertise.ExpertiseCase`) с руководителем.
3. Руководитель назначает экспертов (`ExpertAssignment`) с проверкой роли `expert`, организации и конфликта интересов.
4. Эксперты меняют статус своих заданий и создают замечания (`Remark`); заказчик отвечает (`RemarkResponse`); руководитель/оператор управляют статусами замечаний.
5. После завершения дела, всех назначений и закрытия замечаний формируется заключение (`documents.Conclusion`): предварительный просмотр, PDF, DOCX; подпись ЭЦП доступна уполномоченным пользователям (по правилам `can_sign`).

## 6. Документы и шаблоны

- `Document` — загруженные или сгенерированные документы (типы: заявки, договоры, АВР, экспертные документы, заключения, проектная документация, исходные материалы, ответы на замечания, промежуточные, дополнительные).
- `DocumentTemplate` + `documents/services.py` — генерация по шаблонам (`generate_document`), версии (`DocumentVersion`) с SHA-256, перегенерация из карточки.
- Экспорт: PDF (ReportLab, кириллица), DOCX (`render_docx`, python-docx), Excel (openpyxl) для отчётов.
- Загрузка: до 10 МБ, проверка расширения, MIME и сигнатуры (`core/upload_security.py`).

## 7. Чат и техническая поддержка

- Чат заявки доступен заказчику, исполнителю и менеджерам заявки; сообщения и вложения (изображения/видео/документы до 25 МБ, проверка размера, расширения, MIME и сигнатуры) отдаются через защищённый download-view; есть отметка прочтения.
- Обращение в поддержку (`SupportTicket`) создаёт пользователь; статусы: `new → open → in_progress → waiting → resolved → closed` (допустимые переходы заданы в `SupportTicket.ALLOWED_TRANSITIONS`). Сотрудник `support` (или администратор) отвечает, назначает ответственного, меняет статус; вложения проверяются аналогично чату.

## 8. Уведомления

Создаются серверными событиями (`core/notifications.create_notification`): смена статусов заявок, договоров, АВР, сообщения чата/поддержки и т. п. Отображаются в колокольчике и на `/notifications/`; переход по уведомлению отмечает его прочитанным.

## 9. Сводная матрица участия (кратко)

| Процесс | Заказчик | Исполнитель | Менеджер / админ орг. | Эксперт | Поддержка |
|---|---|---|---|---|---|
| Заявка | создать, редактировать свои, отменить, чат | видеть назначенные | вести статусы | — | — |
| Договор | согласовать, подписать | подписать | создать, редактировать, версии, статусы, PDF/DOCX | — | — |
| Выполнение | принять / вернуть | создать, прогресс, вложения, передать | создать, контролировать, завершить | — | — |
| АВР | принять, подписать | сформировать, подписать | сформировать, завершить, PDF/DOCX | — | — |
| Экспертиза | ответы на замечания | — | дела, назначения, замечания | задания, замечания, документы | — |
| Поддержка | создать обращение | создать обращение | — | — | обрабатывать |

Точные права — в [`roles.md`](roles.md) и серверных проверках представлений.
