# Автоматический CI/CD на FirstVDS

Изменение PR #93. До merge, настройки GitHub и первого успешного автоматического
rollout это **подготовленная реализация, а не подтверждённый production deploy**.

## Путь выпуска

`PR → PR CI → независимый code approval → merge → push-main CI → Release publish
→ automatic deploy → migrations → health/version/HTTPS`.

Оба CI сохранены. PR job не получает production secrets и не публикует образы.
Release запускается только от успешного trusted push-main CI канонического repo;
CI из fork/PR, красный, skipped или неполный набор обязательных jobs не разрешает
выпуск. Перед SSH guard повторно сверяет trusted CI, точный SHA, актуальный main,
Environment policy и merged PR с approval другого участника команды на последний
head commit PR. Dismissed/stale/changes-requested/self/outsider review не подходит.
При 100 reviews guard отказывает, чтобы не пропустить поздний отзыв за страницей API.

GHCR publication сохраняет SHA tag write-once, проверку OCI source/revision и digest.
Только deploy job получает Environment SSH secrets. Дополнительное разрешение
`pull-requests: read` нужно для проверки PR/reviews; новых write permissions нет.
Pinned ED25519 host key, отдельный deploy key, safe bundle, concurrency без отмены
миграций и server-side flock сохранены. Автоматический downgrade/restore БД запрещён.
Прежний controller может вернуть предыдущий image при ошибке только если revision
БД не изменилась; auto rollout не включает rollback_compatible для новой схемы.

При постоянном opt-in автоматический deploy использует **один polling**, а не второй
бот: controller останавливает старых writers, выполняет миграции, запускает текущую
версию и проверяет HTTPS/version. Есть краткая остановка API/бота; это не zero-downtime.

## Однократные действия владельца после review/merge

1. Settings → Branches → main protection: сохранить один approving review,
   dismiss stale approvals, strict required checks `lint`, `types`, `tests`,
   `docker-build`, `ci`; сохранить запреты force-push/delete и resolve conversations.
   Включить **Do not allow bypassing the above settings** (enforce_admins=true).
   На read-only срезе 14.12 enforce_admins=false; агент защиту не менял.
2. Settings → Environments → production: deployment branches — **Protected branches
   only**; убрать Required reviewers и wait timer. Это снимает повторное approval
   релиза, не PR review. Не разрешать admin bypass; guard требует can_admins_bypass=false.
   Существующие SSH_HOST/USER/PORT/DEPLOY_DIR и SSH secrets оставить без изменений.
3. На read-only срезе 14.12 repository flag уже **true**; агент его не менял.
   Сначала убедиться в успешном push-main CI и publish нового SHA. Затем Settings →
   Secrets and variables → Actions → Variables: `PRODUCTION_ROLLOUT_ENABLED=true`.
   Это **постоянное согласие владельца** на следующие trusted main deployments и
   один live polling. Само изменение flag не запускает workflow задним числом.
4. Для первой проверки владелец может явно запустить Release из main с `sha` полного
   проверенного commit, `operation=deploy`, `enable_polling=true`,
   `rollback_compatible=false`. Это ручная проверка, не evidence автоматического
   trigger. Настоящий auto deploy нужно отдельно подтвердить после следующего
   reviewed merge и successful push-main CI: без workflow_dispatch и release approval.

Не запускать deploy из PR-ветки. Агент в рамках PR #93 не меняет GitHub settings,
rollout flag и production; merge выполняет владелец после независимого review.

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

- PR approved другим участником; PR и push-main CI зелёные.
- Release event=workflow_run, source CI event=push/main, SHA совпадает с latest main.
- Guard/publish/deploy success без дополнительного Environment approval.
- OCI revision и deployed digest совпадают с опубликованными.
- TLS verified, /health database=ok, exact /version, healthy services, migrate exited0.
- Один polling; старый volume/данные сохранены, restart/OOM/ConflictError отсутствуют.
- Privacy/rotation и штатный backup проверены; известный routing edge не объявляется
  устранённым изменением CI. Финансовые записи для smoke не требуются.

Инфраструктура и recovery: [FirstVDS](FIRSTVDS.md), [deployment](DEPLOYMENT.md).
Скорость CI и изоляция: [CI](CI.md), [измерения](../reviews/CI_OPTIMIZATION_2026-12-14.md).
