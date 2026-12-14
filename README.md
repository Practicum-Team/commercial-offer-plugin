# Генератор коммерческих предложений

Плагин для подготовки коммерческих предложений по документам компании. По запросу клиента подбираются услуги и товары из каталога, проверяются актуальные цены и условия скидок, рассчитывается стоимость заказа. Результат можно оформить в редактируемый `.docx` по шаблону компании.

Проект рассчитан на работу с несколькими компаниями: для смены каталога, прайса и правил достаточно переключить профиль. Подбор позиций и уточнение пожеланий клиента выполняются с помощью языковой модели, а денежные расчёты и заполнение документа — программно.

## Возможности

- Загрузка каталогов, прайсов, правил и кейсов в SQLite после проверки данных.
- Поиск товаров и услуг по профилю, валюте, дате действия цены и бюджету.
- Расчёт с использованием `Decimal`: количество, скидки по правилам компании, НДС и итоговая стоимость.
- Уточнение недостающих данных до составления предложения.
- Создание редактируемого DOCX из шаблона выбранной компании.
- Сохранение сведений о загрузках и запусках для последующей проверки.

В репозитории есть два учебных профиля: компьютерный сервис (`company_comp_service`) и копицентр (`company_copycenter`). Они отличаются ассортиментом и правилами расчёта.

## Быстрый запуск

Нужен **Python 3.10 или новее**. Команды выполняются из корня проекта.

```bash
python -m pip install -e ".[dev]"
python -m pytest -o addopts=''
python -m commercial_offer.cli --help
```

Пакет использует `python-docx`, `SQLAlchemy` и `openpyxl`; для тестов — `pytest`.

В проверенной версии проекта **85 автоматических тестов** прошли успешно. Они проверяют расчёты, работу с профилями, SQLite, CLI и генерацию документов. Отдельно проводилось пользовательское тестирование плагина в клиенте; его результаты не следует смешивать с результатом `pytest`.

## Установка в клиенте с поддержкой локальных плагинов

Для проверки плагина использовалась локальная установка через каталог плагинов и персональный маркетплейс.

1. Скопируйте папку проекта в `~/.codex/plugins/commercial-offer-plugin`.
2. Установите зависимости в скопированной папке. Для текущего `pyproject.toml` подходит команда `python -m pip install -e .`.
3. Создайте или настройте `~/.agents/plugins/marketplace.json`. Пример конфигурации находится в `.codex-plugin/marketplace.json`. Проверьте, чтобы путь `source.path` указывал на фактическую папку плагина.
4. В клиенте откройте **Плагины → Добавить маркетплейс**, укажите путь к `marketplace.json`.
5. Установите `commercial-offer-plugin` из раздела **Личные**.

Настройка клиента и расположение пользовательских каталогов могут отличаться в другой среде.

## Структура проекта

```text
commercial-offer-plugin/
├── .codex-plugin/                 # манифест плагина и пример маркетплейса
├── profiles/
│   ├── company_comp_service/     # компьютерный сервис
│   └── company_copycenter/       # копицентр
├── skills/commercial-offer-skill/ # сценарий работы плагина
├── src/commercial_offer/         # Python-модули и CLI
├── tests/                        # автоматические тесты
├── evals/                        # клиентские запросы для проверки качества
├── docs/                         # дополнительные технические материалы
├── pyproject.toml
└── README.md
```

Основные модули:

| Модуль | Назначение |
| --- | --- |
| `cli.py`, `config.py` | Команды и конфигурация профилей |
| `importer.py`, `validator.py` | Чтение файлов, проверка структуры и содержимого |
| `storage.py`, `search.py` | Хранение данных в SQLite и поиск |
| `rules.py`, `calculator.py`, `advanced_quote.py` | Правила скидок и расчёт стоимости |
| `profile_adapter.py` | Работа с исходными файлами профиля |
| `proposal_pipeline.py`, `document_preparation.py`, `company_docx.py` | Подготовка данных и генерация DOCX |
| `instrumentation.py` | Учёт запусков и событий |

## Профили компаний

В каждом из двух профилей находятся:

| Файл | Содержимое |
| --- | --- |
| `catalog.csv` | Каталог товаров и услуг |
| `prices.csv` | Цены и периоды их действия |
| `rules.json` | Правила скидок и расчёта |
| `profile.json` | Настройки и сведения о компании |
| `cases.md` | Примеры выполненных работ |
| `template.docx` | Шаблон коммерческого предложения |

Названия колонок в CSV могут различаться, поэтому перед импортом используется схема сопоставления полей (`field_map`).

Проверка и переключение активного профиля:

```bash
python -m commercial_offer.cli profiles-list
python -m commercial_offer.cli profiles-use company_comp_service
python -m commercial_offer.cli template-fields
```

Команда `template-fields` читает шаблон **активного** профиля и не принимает имя компании отдельным аргументом.

## Загрузка данных в SQLite

Загрузка состоит из нескольких этапов:

1. Проверка файлов и определение назначения каждого из них (`profiles-check`, `profiles-inspect`).
2. Подготовка JSON-схемы с именами файлов и соответствием полей.
3. Проверка схемы (`profiles-apply-schema`) и данных (`profiles-validate`).
4. Подтверждение назначения файлов, полей и импорта.
5. Запись в базу (`profiles-commit`).

Пример проверки для компьютерного сервиса (предполагается, что `data-schema.json` уже подготовлен):

```bash
python -m commercial_offer.cli profiles-apply-schema company_comp_service data-schema.json \
  profiles/company_comp_service/catalog.csv \
  profiles/company_comp_service/prices.csv \
  profiles/company_comp_service/rules.json \
  profiles/company_comp_service/cases.md

python -m commercial_offer.cli profiles-validate company_comp_service data-schema.json \
  profiles/company_comp_service/catalog.csv \
  profiles/company_comp_service/prices.csv \
  profiles/company_comp_service/rules.json \
  profiles/company_comp_service/cases.md
```

Если проверки прошли и схема согласована, подтверждения записываются через `profiles-confirm`. Флаг `--yes` используется только после действительного подтверждения пользователем. После этого выполняется импорт:

```bash
python -m commercial_offer.cli profiles-commit company_comp_service data-schema.json \
  profiles/company_comp_service/catalog.csv \
  profiles/company_comp_service/prices.csv \
  profiles/company_comp_service/rules.json \
  profiles/company_comp_service/cases.md \
  --profile-json profiles/company_comp_service/profile.json
```

База по умолчанию создаётся в папке профиля как `profile.sqlite3` и не должна попадать в репозиторий. Подробный формат схемы — в [`data-formats.md`](skills/commercial-offer-skill/references/data-formats.md).

## Подбор и создание КП

После импорта можно получить список позиций с ценами, действующими на указанную дату:

```bash
python -m commercial_offer.cli search-products company_comp_service \
  --currency RUB --purchase-date 2026-12-01
```

Поиск возвращает **кандидатов**, а не готовый заказ: нужно выбрать подходящие позиции, определить количество и при необходимости уточнить запрос клиента.

Для формирования документа используется команда:

```bash
python -m commercial_offer.cli profiles-use company_comp_service
python -m commercial_offer.cli proposal-prepare search-results.json request-schema.json \
  --output proposal.docx --confirmed confirmed.json
```

Здесь:

- `search-results.json` — отобранные позиции, их количество и результат уточнений;
- `request-schema.json` — структурированные данные клиентского запроса;
- `confirmed.json` — подтверждённые текстовые поля шаблона, если они нужны.

**Важно:** нельзя просто сохранить весь вывод `search-products` как `search-results.json` для генерации КП. Формат входного файла расчёта другой. Примеры полей и порядок подготовки описаны в [`data-formats.md`](skills/commercial-offer-skill/references/data-formats.md) и [`workflow.md`](skills/commercial-offer-skill/references/workflow.md).

Суммы, скидки и НДС вычисляются программно. Неизвестные реквизиты или условия не подставляются произвольно: их нужно запросить или оставить незаполненными в соответствии с правилами шаблона.

## Проверка и результаты

Для запуска всех автоматических тестов:

```bash
python -m pytest -o addopts=''
```

Наборы клиентских запросов находятся в `evals/comp_service_requests/` и `evals/copycenter_requests/`. Они используются отдельно от модульных тестов для проверки подбора, уточнений, ограничений бюджета и качества результата.

При интерпретации результатов важно различать:

- прохождение автоматических тестов;
- создание DOCX через CLI;
- работу плагина в клиенте;
- соответствие КП ожидаемому результату на клиентских запросах.

Пройденные тесты не гарантируют отсутствие ошибок на неоднозначных запросах. Поэтому вместе с проверкой расчётов учитывается качество уточняющих вопросов.

## Дополнительные материалы

- [`SKILL.md`](skills/commercial-offer-skill/SKILL.md) — порядок действий плагина и ограничения;
- [`workflow.md`](skills/commercial-offer-skill/references/workflow.md) — последовательность подготовки КП;
- [`data-formats.md`](skills/commercial-offer-skill/references/data-formats.md) — форматы входных JSON;
- [`docs/`](docs/) — технические заметки по отдельным модулям.

Проект подготовлен как учебная разработка. Для применения с реальными клиентами необходимо загрузить актуальные данные компании, проверить условия расчёта и согласовать содержание итогового предложения.
