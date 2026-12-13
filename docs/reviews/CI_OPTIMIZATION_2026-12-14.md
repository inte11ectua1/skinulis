> **Последующее решение владельца14.12.2026:** PR approval gate из этого исторического отчёта удаляется после отказа Release49174802439; существующая branch protection не меняется. Актуальная [политика Release](../operations/AUTOMATIC_CD.md) не требует review metadata. Измерения CI и сохранённые оптимизации ниже остаются действительными.

# PR #93: автодеплой и скорость CI — 14.12.2026

## Scope и границы evidence

[PR #93](https://github.com/inte11ectua1/skinulis/pull/93), ветка
`feat/automatic-production-rollout`, base main `d7e57d99e524b23323dd78503df072be3afb6ade`.
Production/AWS, secrets, variables, Environment и branch protection не изменялись.
Настоящий автоматический deploy требует отдельной проверки **после review/merge**.

## Причина задержки и выбранные изменения

На PR и main сохраняются отдельные CI. До изменения один job последовательно
выполнял unit и PostgreSQL. Большинство интеграционных тестов для каждого случая
создавали/удаляли UUID-БД и заново выполняли всю цепочку Alembic. У кеша уже были hit:
в run47139611779 frozen sync занимал1с; ещё один слой кеширования не решает проблему.

- Обычные integration-тесты используют одну мигрированную UUID-БД на pytest process;
  после зависимых clients/engines выполняется TRUNCATE всех public tables кроме
  alembic_version с RESTART IDENTITY. Это сохраняет реальные commit/rollback и
  независимые соединения конкурентных проверок, без обёртки в общий rollback.
- `schema_migration` сохраняет отдельную **пустую** UUID-БД для исторических
  upgrade/downgrade и DDL probes. `isolated_schema` получает отдельную свежую
  мигрированную БД для намеренно аварийных triggers/functions. Нельзя использовать
  shared DB для изменения схемы. Удаляются только UUID-БД, созданные fixture.
- Добавлены3 реальные проверки отсутствия committed-row и identity-sequence leakage.
  Первый эксперимент обнаружил утечку аварийного trigger между тестами; она
  исправлена изоляцией DDL-тестов, без удаления/skip/xfail проверок rollback.
- Unit и integration выполняются параллельно. Integration matrix имеет3 независимых
  runner-а, PostgreSQL services и БД. По полному `--collect-only -m integration`
  целые файлы распределяются на154,154 и153 теста. Collection не запускает fixtures
  и не считается вторым прогоном тестов. Manifest проверяется на полноту; пустой
  shard/ошибка collection — отказ. Новые test files автоматически учитываются.
- `pytest-xdist` не добавлен: изоляция отдельных runner-ов позволяет получить три
  worker-а без новой зависимости и совместного доступа к одной PostgreSQL.
- Обязательные `lint`, `types`, `tests`, `docker-build`, `ci` сохранены. `tests`
  с always() требует успеха unit и **всех** matrix workers. После проверки наличия
  четырёх raw coverage files выполняется coverage combine и branch threshold60%.
  Исходники app/bot/skinulis_logging и исключение tests остались прежними.
- Сохраняются coverage.xml/txt artifacts. Raw coverage artifacts scoped по run_id,
  run_attempt и suite/shard; include-hidden-files=true, retention1day.
- Setup-uv использует один suffix python-quality при одинаковых Python/lock;
  frozen sync/lock check не убраны. Нет второго кеша .venv. PR cache не используется
  для выпуска production image.
- BuildKit/GHA layer cache и перенос PR image в Release не добавлены: измеренная
  Docker build+smoke длительность55с в последнем baseline не является узким местом.
  PR images не пересекают production trust boundary; trusted Release сохраняет
  свою проверенную сборку и digest/source/revision.

## Измерения двухшардового эксперимента

| Среда / шаг | До | После |
|---|---:|---:|
| GitHub run47131072789 tests job | 693с | см. новые runs ниже |
| GitHub run47139611779 tests job | 616с | см. новые runs ниже |
| Тот же run: unit step | 102с | 126с (job135с, параллельно integration) |
| Тот же run: PostgreSQL step | 488с | 245с /147с (jobs278с /178с) |
| Тот же run: Docker build+smoke job | 55с | 52с, кеширование не менялось |
| Workflow wall time (первый job → конец ci) | 621с | **298с (4:58), ускорение52,01%** |
| Локально, serial integration, без coverage | 458 passed /237,92с | 461 passed /184,50с |

Локальное ускорение serial integration **22,45%** при добавленных3 тестах. Это
измерение на одном Mac/Docker, не обещание такой же доли на GitHub. В baseline
`--durations=30` повторяются setup0,6–0,9с; отдельный real TCP server setup до1,56с.
Самые долгие полезные calls — полноценные финансовые/ботовые сценарии2–3с;
они сохранены. Таймауты не увеличивались. Порог coverage не уменьшался.
Run47139611779 в целом красный из-за Ruff format, хотя tests зелёный; это явно
раскрытый timing baseline, не успешная приёмка старого CI.

[Baseline47131072789](https://github.com/inte11ectua1/skinulis/actions/runs/47131072789),
[baseline47139611779](https://github.com/inte11ectua1/skinulis/actions/runs/47139611779).

Первый новый CI: [49169343275](https://github.com/inte11ectua1/skinulis/actions/runs/49169343275),
code SHA `762e6803d57b333bba82b69361af4aaf30501349`: **8/8 jobs success**, включая
пять прежних required checks. **1411 unit +231+230 PG =1872 passed**,
combined branch **94,10%**, threshold60% сохранён; XML/txt artifact опубликован.
Lint19с, types18с, coverage aggregate10с, final ci4с.

Это первый запуск нового lock/cache key, но не полностью холодный workflow:
ранние jobs сохраняли общий uv cache, integration/aggregate уже получили cache hit.
Повторный cache-hit run фиксируется в описании PR. Полностью cold-system benchmark
не выполнялся; новые и старые timings относятся к разным hosted runner-ам.
Два shards сбалансированы по количеству, не по длительности: 245/147с.
[Повтор49170307710](https://github.com/inte11ectua1/skinulis/actions/runs/49170307710)
с cache hit тоже8/8 success, но wall **377с (6:17)**; pytest durations322,93с/221,74с, jobs359с/253с; combined94,10%.
Таким образом <=10мин выполнено, но предпочтительные3–5мин не стабильны.
После этого выбран эксперимент с3 независимыми shards, а не сокрытие медленного run.

## Выбранные три shards

Code SHA `2903c8934e059f8ef0e3d571dd1c03f472ce5894`,
[CI49171219837](https://github.com/inte11ectua1/skinulis/actions/runs/49171219837).
**9/9 jobs success**, wall **301с (5:01)**, быстрее baseline621с на**51,53%**.
Unit job109с (step102с), PostgreSQL jobs169с/109с/280с (steps141с/81с/244с),
Docker53с, lint22с, types17с, coverage12с, ci4с. Branch coverage**94,10%**.
Количество тестов/исходников не меняется:1411 unit +461 PG; пять прежних required
checks сохранены. Дополнительный runner использует независимую PostgreSQL service;
общей БД между workers нет.

Это результат одного трёхшардового run; повтор на финальном head фиксируется в PR.
По сравнению с лучшим двухшардовым4:58 разница мала и не выдаётся за статистическое
преимущество. Shards по count не идеально сбалансированы по времени. Все измеренные
новые runs укладываются в10мин; предпочтительные3–5мин пока не гарантированы при
вариации hosted runners. Полностью холодный benchmark не выполнялся.

## Ревью release policy и безопасность

Ruff format исправлен. Добавлена защита auto rollout: требуется актуальный main,
trusted push-main CI с пятью обязательными checks, merged PR и APPROVED другого
участника команды на точный head SHA PR. Устаревший/dismissed/rejected/self/outsider
review не разрешает auto deploy. Отдельные unit tests проверяют отказ красного CI,
неверного SHA, disabled flag, stale main, manual CI source и неподходящего Environment.
Дополнительное permission только pull-requests:read у deploy job.

Audit обнаружил новые advisory для транзитивного dev filelock4.2.4; через
`uv lock --upgrade-package filelock==4.3.0` обновлён только этот пакет. Audit снова
без известных уязвимостей в72 пакетах; проверка не выключалась и advisory не игнорировались.
Финансовый код, API, Telegram handlers, миграции и production Compose не менялись.

## Реальные настройки GitHub и следующий этап

На срезе14.12: main strict checks5, required approvals1, dismiss_stale_reviews=true,
**enforce_admins=false**. Environment production: protected branches only,
prevent_self_review=true, reviewers Олег/Лера, can_admins_bypass=false.
Repository rollout flag уже **true**, агент его не менял. Эта конфигурация ещё
требует повторного release approval и не завершает автоматический режим.

Владелец после независимого review/merge должен включить main admin enforcement и
убрать required reviewers/wait timer **только у production Environment**, сохранив
branch policy и запрет bypass. Подробный [порядок](../operations/AUTOMATIC_CD.md).
Агент ничего из этих settings не менял, merge/deploy не запускал. Принятие нового
CD требует реального workflow_run deploy после merge; unit mocks этого не доказывают.
