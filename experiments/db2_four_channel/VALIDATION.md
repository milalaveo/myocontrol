# Проверки локальной реализации

## Release checks, 26 December 2026

The final working tree passed 103 runtime tests and all 14 desktop Playwright
scenarios (5.1 minutes). Desktop formatting, TypeScript/Vite, seven updater tests,
four library tests, seven deployment tests and OpenAPI specification checks passed.
Full integration checks subsequently passed on disposable PostgreSQL 18:
18 data-service tests and 28 ML-service tests, with no skips. OpenAPI snapshots
were regenerated using the pinned API dependency environment. CI independently
provisions isolated databases for the full backend gate.

The new-session scenario was also verified in the Windows executable: two frozen
models were evaluated on identical test recordings, their hashes remained unchanged,
and separate experiment results were persisted. Acquisition was simulated in
automated tests. Test-only collection produces ten accepted trials with no
calibration data and no model training.

The portable catalog includes five original-DB2-trained source packages. Personal
recordings, local databases, rest references and participant-specific models are
excluded from the repository. Earlier validation details below describe the
25 December run.

Проверено 25 декабря 2026 на Windows, в рабочем дереве проекта.

| Проверка | Результат | Локальный журнал |
|---|---|---|
| Runtime: полный unittest discover | 102 пройдено, 179.314 с | `.deps/db2-verified-tests.log` |
| Electron: полный Playwright | 11 пройдено, 3.6 мин | `.deps/db2-verified-e2e.log` |
| Собранный MyoControl.exe: пакеты, перезапуск, обязательный фон | 2 пройдено; 1 сценарий пустого каталога пропущен в packaged-режиме | `.deps/db2-packaged-smoke.log` |
| Библиотека desktop | 4 пройдено | `.deps/db2-library-tests.log` |
| Data service | 3 пройдено; 15 интеграционных проверок пропущено без БД | `.deps/db2-data-tests.log` |
| ML service | 6 пройдено; 9 интеграционных проверок пропущено без БД | `.deps/db2-ml-tests.log` |
| TypeScript/Vite | сборка успешна | `.deps/db2-final-build.log` |
| PyInstaller и Electron unpacked | локальная сборка успешна, без публикации | `.deps/db2-final-runtime-build.log`, `.deps/db2-final-package.log` |
| Повторное обучение всех пяти моделей | точное совпадение численных результатов | `five-class-reproducibility.json` |
| Два полных LOSO-запуска | идентичные предсказания и метрики | `loso-reproducibility.json` |
| Offline / irregular stream / Engine.replay | совпадение 240 окон для каждой модели | `five-class-runtime-verification.json` |

Пустой каталог проверен в полном Playwright-прогоне; packaged-сценарий намеренно пропущен, поскольку требует подмены каталога через доступный только тестовому runtime параметр. Проверки устройства используют тестовый источник; физический BITalino не подключался. Нет проверки точности на размеченных данных BITalino.

В журналах PowerShell вывод unittest в stderr может отображаться как `NativeCommandError`; фактические результаты unittest — `OK`. Сборка Vite сообщает о размере основного bundle; сборка Electron не подписана. Это локальный исполняемый каталог `desktop/release/win-unpacked`, а не опубликованный дистрибутив.
