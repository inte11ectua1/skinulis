# FirstVDS — восстановление production

Production восстановлен 02.12.2026. [Фактическое evidence](../reviews/FIRSTVDS_PRODUCTION_2026-12-02.md).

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

## Действующий транспорт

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
Старые AWS destination variables удалены после успешного защищённого check-transport.

## Runtime

`/opt/skinulis/production.env` — 0600, владелец deployment user; state/backups — 0700.
Новые POSTGRES_PASSWORD/JWT_SECRET_KEY/BOT_SERVICE_TOKEN сгенерированы независимо
на сервере, не копируются в GitHub и не раскрываются. Telegram token введён владельцем скрытым вводом; один polling запущен с разрешения.
POSTGRES_VOLUME=skinulis-production-postgres, project=skinulis-production.
External volumes сохраняют имена; Caddy data/config принадлежат UID10001.
Приложение собирается только на runner и получается из GHCR по digest.

Владелец 02.12 разрешил пустую пользовательскую БД. Проверенный encrypted backup
02.11 восстановлен в изоляции: schema0006, 11 таблиц, 0 пользователей/групп/расходов/компенсаций.
Более поздние данные не восстановлены. PostgreSQL17.11 мигрирован до `0007_user_display_name`: отдельный admin пароль сохранён только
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

## Повтор deployment для демонстрации

Уже выполнены первый запуск и один разрешённый повтор. Разрешение на последующие
запуски не подразумевается: сначала получить согласие владельца на краткую остановку
API/бота. Не менять runtime secrets, volume names или database project.

1. Проверить полный SHA и trusted push-main CI, GHCR digest и OCI revision.
   Проверенный релиз: `95894dd4d2e3b17603b6d67adcdec4feec81d42b`.
2. После отдельного разрешения установить repository flag
   `PRODUCTION_ROLLOUT_ENABLED=true`.
3. Actions → Release → Run workflow, branch `main`; `sha` — полный проверенный SHA,
   `operation=deploy`, `enable_polling=true`, `rollback_compatible=false`.
   Polling допустим только с отдельным разрешением владельца.
4. Олег или Лера: Review deployments → production → Approve and deploy.
   Не обходить Environment и не заменять workflow ручным запуском Compose.
5. Дождаться guard/publish/deploy success. Publish переиспользует immutable образ
   того же SHA, но controller действительно останавливает writers, запускает migrate,
   пересоздаёт API/бота и повторяет health/version/HTTPS probes.
6. После любой завершившейся попытки вернуть flag `false` и проверить значение.
7. Проверить /health, exact /version, контейнеры, один polling, сохранность данных,
   отсутствие restart/OOM/ConflictError. Не выполнять destructive rollback/downgrade.

Первый deploy job занял 84 секунды (SSH/controller 70), повтор — 75 секунд
(SSH/controller 62). Это длительность job без ожидания человеческого approval,
а не гарантированная длительность недоступности. Данные всех таблиц до/после
повтора совпали, volume PostgreSQL сохранён. Подробные ссылки и ограничения —
в evidence выше.

## Резервное копирование

Из установленного доверенного release bundle штатный helper:

```sh
python3 -m scripts.backup_postgres --directory /opt/skinulis/backups
```

Backup создаётся с ограниченными правами; не публиковать dump и не прикладывать
его к GitHub. Проверять `pg_restore --list`, SHA256 и восстановление только в
изолированную PostgreSQL без production volume. Off-host копия зашифрована age;
identity хранится в macOS Keychain, не в Git или рядом с архивом. Независимая
офлайн-копия recovery identity пока NOT VERIFIED. Database-only dump не включает
cluster-global roles/пароли; восстановление требует отдельной подготовки ролей.

## Границы приёмки

HTTPS, API, один live polling и повторный deploy проверены. Владелец подтвердил
ответ `/start`; полный трёхпользовательский E2E этим не подтверждён. Известный
foreign-authority absolute-form routing edge возвращает пустой200 вместо отказа;
строгий routing contract остаётся FAIL. Старые AWS отчёты сохранены как история.
