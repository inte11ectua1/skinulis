# FirstVDS: production восстановлен 02.12.2026

## Решение и границы

**Восстановление VERIFIED; полное соответствие официальному DoD не подтверждено.**
Владелец разрешил новую пустую пользовательскую БД, первый публичный запуск и один
повтор той же версии. Старый AWS не изменялся. Более поздние старые пользовательские
данные не восстановлены: доступная копия 02.11 была пустой по пользовательским таблицам.
Новые rollout требуют нового разрешения. Issues автоматически не закрывались.

- Production: https://stimas03.clodocd.com
- Бот: https://t.me/skinulis_expenses_bot
- Точный release/main на момент запусков: `95894dd4d2e3b17603b6d67adcdec4feec81d42b`.
- Image: `ghcr.io/inte11ectua1/skinulis@sha256:afc7550bb17c1625d0e11f240c4a3ccd8bf50a417e0c8eec8d7c3c8c69deece5`.
- GHCR manifest digest, OCI revision/source, linux/amd64 и runtime image сверены.
  Последующий документационный main не означает автоматический production deployment.

## GitHub evidence

| Проверка | Результат | Evidence |
|---|---|---|
| Security dependencies | PR #89 merged; audit: 72 packages, без известных уязвимостей на дату проверки | [PR #89](https://github.com/inte11ectua1/skinulis/pull/89) |
| FirstVDS transport | PR #90 merged, без изменений бизнес-логики/API/бота | [PR #90](https://github.com/inte11ectua1/skinulis/pull/90) |
| Trusted push-main CI | lint/types/tests/docker-build/ci: 5/5 | [CI](https://github.com/inte11ectua1/skinulis/actions/runs/46855411292) |
| Immutable publish | success | [Publish](https://github.com/inte11ectua1/skinulis/actions/runs/46857377402) |
| Protected SSH check | success, independent approval Valeria18-new | [Transport](https://github.com/inte11ectua1/skinulis/actions/runs/46857950525) |
| Первый deploy | guard/publish/deploy success, approval Valeria18-new | [Deploy](https://github.com/inte11ectua1/skinulis/actions/runs/46860358999) |
| Повтор того же release | success, approval pylinolg-max | [Повтор](https://github.com/inte11ectua1/skinulis/actions/runs/46862652377) |
| Rollout flag | после обеих попыток возвращён и прочитан `false` | GitHub repository variable read-back оператором |

У обоих deploy: `operation=deploy`, `enable_polling=true`,
`rollback_compatible=false`, полный одинаковый SHA. Независимое Environment approval
не заменяет code review: для PR #89 независимый APPROVED-review API не обнаружен.
Исторические ограничения процесса не объявляются устранёнными.

В CI transport PR: **1383 unit +458 PostgreSQL**, branch coverage app+bot **94,10%**.
Локально: 1383 unit +458 PG; combined branch **93,90%**, unit-only **84,68%**.
Ruff, format, mypy165, pre-commit/secrets, frozen sync, lock check, pip check и audit
прошли. AMD64 Docker build выполнен реально локально и в CI, образ получен на VDS.

## Внешняя приёмка после первого запуска и повтора

| Проверка | Фактический результат |
|---|---|
| HTTPS | доверенная цепочка, TLS1.3, Let's Encrypt YE1; проверка сертификата включена |
| Certificate expiry | 02.03.2027 09:27:17 UTC |
| HTTP → HTTPS | 308 |
| GET /health | 200, `status=ok`, `database=ok` |
| GET /version | 200, точный полный SHA выше |
| /docs, /openapi.json | 200 / 200 |
| /internal, /internal/ и 12 encoded/normalized вариантов | 404, пустое тело |
| Foreign-authority absolute-form `https://localhost/internal/users/me` | **FAIL**: пустой200 вместо отказа |
| Request ID | сервер генерирует UUID; входящий X-Request-ID не обязан отражаться |
| Telegram /start | владелец подтвердил «работает»; это owner-reported smoke, не полный E2E |

Certificate SHA256: `06af24da5aae205c93e5dd13b4207454cc5179d0c61494bc2623c5e57af81618`.
Routing edge уже зафиксирован в прежнем M6-аудите, Caddy policy при восстановлении
не менялась. Выдача внутренних данных или обход authentication не доказаны;
строгий контракт отказа всё равно FAIL. Не считать отсутствие тела устранением бага.

Приватная проверка из bot network: missing service credential →401, корректный
credential для несуществующего synthetic actor →404; тот же путь снаружи →404.
API подключён только к internal networks, поэтому отсутствие публичного DNS внутри
API ожидаемо. Bot имеет отдельный egress, но не подключён к database network.

## Runtime и сохранность

После повтора: API, PostgreSQL, Caddy и bot **healthy**, migrate **exited0**;
restart_count=0, OOM=false. Ровно **один Python polling-процесс**. Image API/bot/migrate
и current release state совпадают с digest/SHA выше. PostgreSQL **17.11**,
Alembic **`0007_user_display_name`**. Повтор не является no-op: deployment controller
заново выполнял orchestration/migrate/probes.

| Измерение | Первый запуск | Повтор |
|---|---:|---:|
| Deploy job без ожидания approval | 84 с | 75 с |
| SSH/controller step | 70 с | 62 с |

Длительность job не является измерением полного downtime. Сравнены только безопасные
SHA256 fingerprints и counts всех public tables до/после повтора: **точное совпадение**.
PostgreSQL named volume `skinulis-production-postgres` сохранён; Caddy volumes также
сохранены. Agent не выполнял финансовые записи, destructive rollback или downgrade.

Runtime `skinulis`: LOGIN, owner/DDL своей БД, NOSUPERUSER/NOCREATEDB/NOCREATEROLE/
NOREPLICATION/NOBYPASSRLS. Отдельный `skinulis_db_admin` проверен новым соединением;
его пароль только на сервере вне runtime env. Bootstrap OID10 сохранён как
техническая superuser role с NOLOGIN/password NULL. Это не доступный runtime login.

Сэмпл после повтора: API200, bot11, Caddy46, migrate4 строки; все JSON. В сэмпле
нет ERROR/CRITICAL, TelegramConflictError, JWT/token patterns или буквальных runtime
secrets. Непустые sensitive keys не обнаружены; пустой ACME email у Caddy не является
пользовательскими данными. Это ограниченная выборка, а не доказательство всех будущих
логов. Docker json-file rotation **5m ×3**, compress=true у всех сервисов.

## Сервер и сеть

FirstVDS, Амстердам, Ubuntu24.04.5 AMD64, 1CPU, RAM1.8GiB, 40GB NVMe;
тариф владельца 899₽/месяц. Дополнительные платные ресурсы не создавались.
Docker29.10.1/Compose5.8.1 установлены из официального APT Docker; daemon enabled.
Существующий zram около899MiB сохранён, disk swap не добавлялся, reboot не выполнялся.
После повтора: RAM available953MiB, swap used4,2MiB, disk free35GiB (7% used).
Root SSH/password auth выключены после проверки отдельного admin reconnect/sudo.
Deploy user без sudo, но Docker group **root-equivalent**; ключ отдельный от admin.
Host key независимо сверен владельцем через FirstVDS noVNC, StrictHostKeyChecking=yes.

UFW допускает TCP22/80/443. Docker bindings публикуют только Caddy80/443;
DB/API/Docker API не опубликованы. Из-за динамических GitHub runner IP SSH доступен
публично с key-only authentication и pinned host key. Это раскрытое ограничение.
Внешний TCP-скан с Mac через utun даёт ложноположительные connect даже для закрытых
портов; независимое внешнее подтверждение фильтрации TCP **NOT VERIFIED**.
Server-side bindings/listeners/firewall проверены; успешный TCP connect через tunnel
не выдаётся за доступ к PostgreSQL/API.

## Backup / restore

После миграций штатный helper создал custom-format database dump. `pg_restore --list`
успешен, TOC84entries. SHA256 server dump и данных при переносе совпал:

`efffc18181d0009dd63b86144f8bd0c1e5bece722f50dd8fa11f80605aeb6dae`.

Off-host копия на Mac зашифрована age,0600; plaintext dump на Mac не сохранялся.
Ciphertext SHA256:

`40fe8606065dbf59d043a94572cbc7d2a4524095d8b5b273366b16ea471c28a5`.

Recovery identity получена из существующего macOS Keychain только в памяти, не
печатается и не сохраняется рядом с архивом. Реальное расшифрование проверено.
Независимая offline recovery-копия identity **NOT VERIFIED**: владелец должен
обеспечить её сохранность до критичных данных. FileVault не объявляется включённым.

Restore реально выполнен в отдельном Docker PostgreSQL17.11, network none,
tmpfs PGDATA, без production volume. Схема/revision0007 и fingerprints/counts всех
таблиц совпали с source snapshot. После проверки временный контейнер удалён;
production DB/volume не сбрасывались. Отдельно созданы disposable admin/runtime роли
и проверены ограниченные runtime flags. Database-only dump **не содержит глобальные
роли/пароли**, а restore с no-owner/no-acl **не доказывает полное восстановление ACL**.
Административный production credential не копировался.

## Осталось

- Исправить и независимо проверить known absolute-form routing edge отдельной задачей.
- Провести полный synthetic E2E через три настоящих Telegram-аккаунта; smoke /start
  и healthy polling не подтверждают финансовые сценарии.
- Подтвердить независимую offline recovery-копию age identity и внешнюю TCP-фильтрацию
  с клиента без текущего Mac tunnel.
- Исторические p95/approval/admin bypass/formal logging ограничения и официальный
  DoD остаются предметом учебной приёмки. Восстановление их не отменяет.
- Любой следующий deployment/polling change — новое явное разрешение и независимый
  Environment approval, без ручного обхода CD. [Операторский порядок](../operations/FIRSTVDS.md).
