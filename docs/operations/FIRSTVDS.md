# FirstVDS — восстановление production

Подготовка 02.12.2026. Публичный rollout **ещё не выполнен**.

## Назначение и доступ

- FirstVDS, Амстердам; Ubuntu 24.04.5 LTS, AMD64, 1 CPU, 2 GB RAM, 40 GB NVMe.
- Адрес SSH: `80.173.66.152`, HTTPS hostname: `stimas03.clodocd.com`.
- `skinulis-admin`: отдельный административный ключ и sudo; консоль провайдера — recovery.
- `skinulis-deploy`: отдельный CI key с `restrict`, без sudo, доступ к Docker.
  Docker group предоставляет root-equivalent полномочия: это доверенный release operator,
  а не sandbox. GitHub key не используется для административного входа.
- Host ED25519 fingerprint независимо сверен владельцем через FirstVDS noVNC.
  Не использовать accept-new, StrictHostKeyChecking=no или пересоздание pin без проверки.
- Публичные входящие TCP: 22/80/443. Разрешённый SSH-порт необходим для динамических
  GitHub-hosted runners; обязательны key-only authentication и Environment approval.
  DB, API и Docker socket не публикуются. Docker published ports обходят обычные UFW
  input rules, поэтому отсутствие `ports` у DB/API проверяется отдельно.

## Актуальный транспорт после принятия этого PR

`trusted push-main CI → Release publish GHCR SHA/digest → independent production
Environment approval → SSH → прежний deployment controller → Compose`.
AWS IAM/OIDC/SSM не вызываются активным workflow; permissions deploy — contents/actions read.
Исторические AWS helpers, policies и evidence сохранены; legacy identity validator
отделён от действующего transport и покрыт прежними тестами.

Остаются без ослабления: main ancestry и trusted CI guard, повторная проверка guard
после approval, immutable digest и OCI revision, безопасный bundle allowlist,
StrictHostKeyChecking, отдельный deploy key, rollout flag, concurrency/flock,
миграции перед API и health/version/TLS проверки. Никаких ручных Docker rollout.

## Environment

Существующий `production` Environment: independent reviewer Олег или Лера,
prevent self-review, protected branches, admin bypass запрещён.
Variables: SSH_HOST, SSH_USER=skinulis-deploy, SSH_PORT=22, SSH_DEPLOY_DIR=/opt/skinulis.
Secrets: SSH_PRIVATE_KEY (отдельный CI key), SSH_KNOWN_HOSTS (проверенный ED25519).
PRODUCTION_ROLLOUT_ENABLED=false до отдельного разрешения на rollout.
Старые AWS variables пока сохраняются для истории и не используются новым workflow.

## Runtime

`/opt/skinulis/production.env` — 0600, владелец deployment user; state/backups — 0700.
Новые POSTGRES_PASSWORD/JWT_SECRET_KEY/BOT_SERVICE_TOKEN сгенерированы независимо
на сервере, не копируются в GitHub и не раскрываются. Telegram token пока пустой.
POSTGRES_VOLUME=skinulis-production-postgres, project=skinulis-production.
External volumes сохраняют имена; Caddy data/config принадлежат UID10001.
Приложение собирается только на runner и получается из GHCR по digest.

Владелец 02.12 разрешил пустую пользовательскую БД. Проверенный encrypted backup
02.11 восстановлен в изоляции: schema0006, 11 таблиц, 0 пользователей/групп/расходов/компенсаций.
Более поздние данные не восстановлены. Private PostgreSQL подготовлен без миграций: отдельный admin пароль сохранён только
на сервере, runtime LOGIN/owner и DDL проверены новыми соединениями,
SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS сняты.
Bootstrap PostgreSQL role OID10 сохранена под техническим именем с NOLOGIN/password NULL;
отдельная runtime skinulis использует прежний новый runtime-secret.
Новый baseline создаётся штатными миграциями, а не старым dump.
Database-only dump не содержит cluster-global roles и не восстанавливает их пароли.
Обычные повторные migrations безопасны, downgrade/restore production автоматически не выполняется.

## Безопасный ввод Telegram token

Сначала владелец должен подтвердить отсутствие старого polling. Если AWS недоступен,
перевыпустить токен **существующего** @skinulis_expenses_bot через BotFather:
это лишит старый экземпляр возможности работать с прежним токеном. Сам токен
не присылать в чат или GitHub. Не запускать getUpdates для проверки второго polling.

На Mac подключиться ключом как skinulis-admin и открыть защищённый интерактивный
Python-ввод на сервере:

```sh
ssh -t -i ~/.ssh/skinulis_firstvds_admin -o StrictHostKeyChecking=yes skinulis-admin@80.173.66.152 \
  "sudo -n python3 /usr/local/libexec/skinulis-set-telegram-token.py"
```

Токен вводится через
скрытый prompt, валидируется локально и записывается в существующий env, без передачи
в аргументах процесса и без печати. До отдельного разрешения rollout бот не запускается.

## Порядок приёмки и демонстрации

1. Merge security PR #89 после независимого review; обновить/recheck PR #88.
2. Review/merge FirstVDS transport PR; дождаться нового push-main CI 5/5 и publish.
3. Release из main: operation=check-transport, exact verified SHA,
   enable_polling=false, rollback_compatible=false; независимый Environment approval.
   Локальный SSH не заменяет этот GitHub runner check.
4. После подготовки данных/токена и отдельного разрешения: flag=true,
   operation=deploy, sha=полный verified main, enable_polling=true,
   rollback_compatible=false; approval Олега/Леры. После попытки flag=false.
5. Реально проверить HTTPS chain, /health database=ok, exact /version,
   /docs, /openapi.json, private /internal, containers/revision/volumes,
   один polling, JSON/privacy/rotation, backup и изолированный restore.
6. Повторный deploy того же SHA: controller не содержит раннего возврата по равенству
   SHA; publish переиспользует образ, controller снова выполняет orchestration/migrate/probes.
   Это анализ кода; реальная длительность/сохранность данных при повторе пока не измерены.

**Продуктовые сценарии и официальная учебная приёмка не объявляются пройденными
на основании этой подготовки.** Старые AWS отчёты остаются историческими.

## Проверки подготовки (02.12.2026)

- Security PR #89: CI 5/5, 1382 unit +458 PG locally, audit clean.
- FirstVDS transport: 78 профильных тестов; полный unit: 1383 passed,
  unit-only app+bot branch coverage 84.68% (это не объединённый результат CI).
- Ruff, format, mypy165, pre-commit/secrets, frozen sync и dependency check пройдены.
- Docker AMD64 build выполнен локально; на VDS выполнен настоящий GHCR pull
  SHA047e293/digest7f83c0ef…, revision/source/user/architecture проверены.
- Только private PostgreSQL17.11 запущен, без портов; новых миграций/публичных сервисов нет.
- Runtime/admin password-auth и runtime transactional DDL/rollback проверены новыми соединениями.
- Controller dry-run на VDS прошёл, секреты не печатались.
- Положительный pinned SSH и отказ при неверном host key проверены с Mac;
  **GitHub runner check-transport ещё pending до merge**.
- Firewall TCP22/80/443, Docker API/8000/5432 не опубликованы; admin/deploy reconnect verified.
- В системе уже имелся zram899MiB. Он сохранён; незашифрованный disk swap не добавлялся.
- После обновлений ОС reboot не требовался; перезагрузок не выполнялось.
- Protected Environment не изменён, rollout=false. API/Caddy/polling не запускались.

Публичный HTTPS и фактический повторный deployment пока NOT VERIFIED.
