# Автоматический CI/CD на FirstVDS

Политика владельца от14.12.2026: merge в main и зелёного trusted CI достаточно
для автоматического Release. PR #93 merged; [Release49174802439](https://github.com/inte11ectua1/skinulis/actions/runs/49174802439)
остановился до SSH из-за дополнительного PR approval gate. Исправление удаляет этот
gate; успешный live rollout необходимо подтвердить отдельно после merge исправления.

## Путь выпуска

`PR → PR CI → merge по существующим правилам ветки → push-main CI → Release publish
→ automatic deploy → migrations → health/version/HTTPS`.

Оба CI сохранены. PR job не получает production secrets и не публикует образы.
Release запускается только от успешного trusted push-main CI канонического repo;
CI из fork/PR, красный, skipped или неполный набор обязательных jobs не разрешает
выпуск. Перед SSH guard повторно сверяет trusted CI, точный SHA, актуальный main,
Environment policy и rollout flag. Наличие/личность reviewer, список approvals и
связь merge SHA с PR через GitHub API не проверяются. Branch protection остаётся
источником правил merge; Release не добавляет к ним отдельного approval gate.

GHCR publication сохраняет SHA tag write-once, проверку OCI source/revision и digest.
Только deploy job получает Environment SSH secrets. Для guard достаточно
`contents: read` и `actions: read`; ненужное `pull-requests: read` удалено.
Pinned ED25519 host key, отдельный deploy key, safe bundle, concurrency без отмены
миграций и server-side flock сохранены. Автоматический downgrade/restore БД запрещён.
Прежний controller может вернуть предыдущий image при ошибке только если revision
БД не изменилась; auto rollout не включает rollback_compatible для новой схемы.

При постоянном opt-in автоматический deploy использует **один polling**, а не второй
бот: controller останавливает старых writers, выполняет миграции, запускает текущую
версию и проверяет HTTPS/version. Есть краткая остановка API/бота; это не zero-downtime.

## Текущее состояние и запуск после merge

- Branch protection не менять. На срезе14.12 остаются strict required checks5,
  required approvals1 и enforce_admins=false. Возможность администратора обойти
  правила main — известное ограничение; Release самостоятельно reviews не проверяет.
- Production Environment уже настроен: Protected branches only, без Required
  reviewers/wait timer, can_admins_bypass=false. SSH destination variables и secrets
  остаются прежними; дополнительные ручные approval релиза не нужны.
- Repository flag уже true и этим исправлением не меняется. Это постоянное разрешение
  владельца на новые trusted main deployments с одним polling. False запрещает новые
  выкладки, не останавливая работающую версию.
- После merge исправления дождаться нового push-main CI и **нового** Release
  event=workflow_run. Обычный путь не требует workflow_dispatch. Перезапуск старого
  failed Release может снова использовать старый transport; не считать его проверкой
  исправленного workflow. Из PR-ветки production не выкладывается.
- При необходимости остаются manual publish/check-transport/deploy с полным
  проверенным main SHA, explicit polling и rollback_compatible=false.

Агент не выполняет merge и не меняет branch protection. Новая политика относится
к Release, не отменяет существующие настройки GitHub или учебные требования ревью.

## Диагностика отказов

Release печатает статический reason code и понятное сообщение: например,
`rollout_disabled`, `stale_main`, `sha_mismatch`, `required_checks`,
`environment_policy`, `provenance`. Это позволяет отличить несовпадение SHA,
неуспешный CI, выключенный flag и неподходящую политику Environment.
HTTP-ошибки содержат только числовой статус и совет проверить permissions/access.
Не печатаются тексты произвольных исключений, HTTP bodies/headers, токены,
Git/Docker stderr или приватная конфигурация. Неизвестные ошибки дают
`unexpected_error`, без traceback/credentials.

## Отключение и восстановление

`PRODUCTION_ROLLOUT_ENABLED=false` запрещает новые auto deployments и manual deploy;
публикация проверенного образа может продолжаться. Flag не останавливает уже
работающее приложение и не должен прерывать начатую миграцию. Перед SSH guard и
transport проверяют переданное значение flag; уже стартовавшую попытку считать
действующей, не использовать переключение flag как аварийное прерывание БД.

В новом автоматическом режиме **не возвращать flag false после каждого успеха**:
это постоянный opt-in, пока владелец не отключит его. Старые отчёты с false после
каждой попытки описывают ручной режим 02.12. Ручной Release publish/check-transport
и deploy остаётся для диагностики/восстановления. Для deploy временно разрешить
rollout, выбрать trusted main SHA и явно определить polling; после разовой ручной
работы без постоянного opt-in вернуть false. Не выполнять destructive rollback,
restore поверх рабочей БД, смену volumes или автоматический downgrade.

## Приёмка после merge

- PR и push-main CI зелёные; merge выполнен согласно действующим GitHub rules.
  Release не проверяет approvals и не ограничивает личность reviewer.
- Release event=workflow_run, source CI event=push/main, SHA совпадает с latest main.
- Guard/publish/deploy success без дополнительного Environment approval.
- OCI revision и deployed digest совпадают с опубликованными.
- TLS verified, /health database=ok, exact /version, healthy services, migrate exited0.
- Один polling; старый volume/данные сохранены, restart/OOM/ConflictError отсутствуют.
- Privacy/rotation и штатный backup проверены; известный routing edge не объявляется
  устранённым изменением CI. Финансовые записи для smoke не требуются.

Инфраструктура и recovery: [FirstVDS](FIRSTVDS.md), [deployment](DEPLOYMENT.md).
Скорость CI и изоляция: [CI](CI.md), [измерения](../reviews/CI_OPTIMIZATION_2026-12-14.md).
