# Adatbázis-dokumentáció

SQLite (WAL, foreign_keys=ON, busy_timeout), SQLAlchemy 2 ORM (`backend/models.py`), migrációk: Alembic (`alembic/versions/`). Indításkor az alkalmazás automatikusan `upgrade head`-et futtat; a v0.1-es (Alembic előtti) adatbázist `*.v01-*.bak` néven félreteszi és újat hoz létre. PostgreSQL: `DATABASE_URL=postgresql+psycopg://...` (dialektus-specifikus elem csak a SQLite PRAGMA-k, amelyek csak SQLite-nál futnak).

Kulcselvek:
- A műszak (`assignments`) saját másolatot tárol a kezdés/vég időpontról és percről: a műszaktípus későbbi módosítása nem írja át visszamenőleg a beosztást. Éjfélen/hónap-/évhatáron átnyúló műszak `start_at`/`end_at` alapján kezelt.
- Munkarendi szabályok és súlyok: `config_versions` (verziózott, a legmagasabb verzió érvényes; a generálási futások és beosztásverziók rögzítik a használt verziót).
- Publikáláskor `hour_balances` rögzíti a havi egyenleget (áthozat a következő hónapra); `schedule_versions` pillanatképeket tárol (JSON).
- Kompetencia: `employee_competencies.granted=false` sor kivételt jelent (az öröklött szint eltávolítása).
- Minden konfigurációs és beosztási módosítás az `audit_log` táblába kerül.

## `app_meta`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `key` | VARCHAR(60) | PK |
| `value` | TEXT | kötelező |

## `competencies`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `code` | VARCHAR(40) | kötelező, egyedi |
| `name` | VARCHAR(120) | kötelező |
| `description` | TEXT | kötelező |
| `hierarchy_group` | VARCHAR(40) |  |
| `hierarchy_level` | INTEGER |  |
| `color` | VARCHAR(16) | kötelező |
| `sort_order` | INTEGER | kötelező |
| `active` | BOOLEAN | kötelező |

## `devices`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `name` | VARCHAR(120) | kötelező, egyedi |
| `working` | BOOLEAN | kötelező |
| `note` | VARCHAR(300) | kötelező |
| `changed` | DATETIME | kötelező |

## `documents`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `title` | VARCHAR(120) | kötelező |
| `body` | TEXT | kötelező |
| `version` | INTEGER | kötelező |
| `created` | DATETIME | kötelező |

Egyedi: (title, version)

## `holidays`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `day` | DATE | kötelező, egyedi |
| `name` | VARCHAR(120) | kötelező |
| `kind` | VARCHAR(16) | kötelező |

## `institutions`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `name` | VARCHAR(160) | kötelező, egyedi |

## `shift_types`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `code` | VARCHAR(8) | kötelező, egyedi |
| `name` | VARCHAR(80) | kötelező |
| `start_time` | VARCHAR(5) | kötelező |
| `duration_minutes` | INTEGER | kötelező |
| `is_night` | BOOLEAN | kötelező |
| `color` | VARCHAR(16) | kötelező |
| `sort_order` | INTEGER | kötelező |
| `active` | BOOLEAN | kötelező |

## `departments`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `institution_id` | INTEGER | FK → institutions.id, kötelező |
| `code` | VARCHAR(40) | kötelező, egyedi |
| `name` | VARCHAR(160) | kötelező |
| `active` | BOOLEAN | kötelező |

## `employees`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `department_id` | INTEGER | FK → departments.id |
| `code` | VARCHAR(20) | kötelező, egyedi |
| `name` | VARCHAR(100) | kötelező |
| `job` | VARCHAR(80) | kötelező |
| `active` | BOOLEAN | kötelező |
| `employment_pct` | INTEGER | kötelező |
| `individual_monthly_hours` | INTEGER |  |
| `overtime_allowed` | BOOLEAN | kötelező |
| `created` | DATETIME | kötelező |

## `sections`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `department_id` | INTEGER | FK → departments.id, kötelező |
| `code` | VARCHAR(40) | kötelező |
| `name` | VARCHAR(120) | kötelező |
| `color` | VARCHAR(16) | kötelező |
| `sort_order` | INTEGER | kötelező |
| `active` | BOOLEAN | kötelező |

Egyedi: (department_id, code)

## `employee_competencies`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `employee_id` | INTEGER | PK, FK → employees.id |
| `competency_id` | INTEGER | PK, FK → competencies.id |
| `granted` | BOOLEAN | kötelező |

## `hour_balances`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `employee_id` | INTEGER | PK, FK → employees.id |
| `month` | VARCHAR(7) | PK |
| `target` | FLOAT | kötelező |
| `planned` | FLOAT | kötelező |
| `credited` | FLOAT | kötelező |
| `carry_in` | FLOAT | kötelező |
| `carry_out` | FLOAT | kötelező |
| `computed_at` | DATETIME | kötelező |

## `hour_frames`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `month` | VARCHAR(7) | kötelező |
| `target_hours` | FLOAT | kötelező |
| `note` | VARCHAR(300) | kötelező |

Egyedi: (employee_id, month)

## `notifications`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `text` | VARCHAR(500) | kötelező |
| `read` | BOOLEAN | kötelező |
| `created` | DATETIME | kötelező |

## `positions`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `section_id` | INTEGER | FK → sections.id, kötelező |
| `code` | VARCHAR(40) | kötelező, egyedi |
| `name` | VARCHAR(120) | kötelező |
| `stations` | JSON | kötelező |
| `competency_id` | INTEGER | FK → competencies.id, kötelező |
| `default_min` | INTEGER | kötelező |
| `default_max` | INTEGER | kötelező |
| `sort_order` | INTEGER | kötelező |
| `active` | BOOLEAN | kötelező |

## `schedule_wishes`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `month` | VARCHAR(7) | kötelező |
| `day` | DATE | kötelező |
| `kind` | VARCHAR(10) | kötelező |
| `shift_type_id` | INTEGER | FK → shift_types.id |

Egyedi: (employee_id, day)

## `shift_type_sections`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `shift_type_id` | INTEGER | PK, FK → shift_types.id |
| `section_id` | INTEGER | PK, FK → sections.id |

## `users`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `username` | VARCHAR(80) | kötelező, egyedi |
| `salt` | VARCHAR(64) | kötelező |
| `password` | VARCHAR(128) | kötelező |
| `role` | VARCHAR(16) | kötelező |
| `employee_id` | INTEGER | FK → employees.id |
| `active` | BOOLEAN | kötelező |

## `acknowledgements`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `document_id` | INTEGER | PK, FK → documents.id |
| `user_id` | INTEGER | PK, FK → users.id |
| `at` | DATETIME | kötelező |

## `assignments`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `month` | VARCHAR(7) | kötelező |
| `day` | DATE | kötelező |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `position_id` | INTEGER | FK → positions.id, kötelező |
| `shift_type_id` | INTEGER | FK → shift_types.id, kötelező |
| `station` | VARCHAR(40) |  |
| `start_at` | DATETIME | kötelező |
| `end_at` | DATETIME | kötelező |
| `minutes` | INTEGER | kötelező |
| `is_night` | BOOLEAN | kötelező |
| `locked` | BOOLEAN | kötelező |
| `source` | VARCHAR(16) | kötelező |
| `note` | VARCHAR(300) | kötelező |
| `created` | DATETIME | kötelező |

Egyedi: (employee_id, day, shift_type_id)

## `audit`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `actor` | INTEGER | FK → users.id |
| `action` | VARCHAR(60) | kötelező |
| `entity` | VARCHAR(60) | kötelező |
| `detail` | VARCHAR(500) | kötelező |
| `data` | JSON |  |
| `created` | DATETIME | kötelező |

## `config_versions`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `kind` | VARCHAR(20) | kötelező |
| `version` | INTEGER | kötelező |
| `data` | JSON | kötelező |
| `note` | VARCHAR(300) | kötelező |
| `author_id` | INTEGER | FK → users.id |
| `created` | DATETIME | kötelező |

Egyedi: (kind, version)

## `evaluations`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `author_id` | INTEGER | FK → users.id, kötelező |
| `month` | VARCHAR(7) | kötelező |
| `score` | INTEGER | kötelező |
| `note` | VARCHAR(1000) | kötelező |
| `shared` | BOOLEAN | kötelező |
| `created` | DATETIME | kötelező |

Egyedi: (employee_id, author_id, month)

## `generation_runs`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `month` | VARCHAR(7) | kötelező |
| `status` | VARCHAR(20) | kötelező |
| `solver_status` | VARCHAR(20) | kötelező |
| `author_id` | INTEGER | FK → users.id |
| `created` | DATETIME | kötelező |
| `duration_s` | FLOAT | kötelező |
| `params` | JSON | kötelező |
| `rules_version` | INTEGER |  |
| `weights_version` | INTEGER |  |
| `summary` | JSON | kötelező |
| `proposal` | JSON | kötelező |
| `diagnostics` | JSON | kötelező |
| `applied_at` | DATETIME |  |

## `months`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `month` | VARCHAR(7) | PK |
| `published` | BOOLEAN | kötelező |
| `deadline` | DATE |  |
| `approved_at` | DATETIME |  |
| `approved_by` | INTEGER | FK → users.id |
| `approval_note` | VARCHAR(500) | kötelező |
| `published_at` | DATETIME |  |
| `published_by` | INTEGER | FK → users.id |
| `publish_note` | VARCHAR(500) | kötelező |

## `preferences`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `employee_id` | INTEGER | PK, FK → employees.id |
| `month` | VARCHAR(7) | PK |
| `overtime` | BOOLEAN | kötelező |
| `max_hours` | INTEGER | kötelező |
| `preferred_position_id` | INTEGER | FK → positions.id |
| `prefers_long_blocks` | BOOLEAN | kötelező |
| `note` | VARCHAR(500) | kötelező |
| `submitted_at` | DATETIME |  |

## `schedule_versions`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `month` | VARCHAR(7) | kötelező |
| `number` | INTEGER | kötelező |
| `kind` | VARCHAR(20) | kötelező |
| `label` | VARCHAR(200) | kötelező |
| `created` | DATETIME | kötelező |
| `author_id` | INTEGER | FK → users.id |
| `rules_version` | INTEGER |  |
| `data` | JSON | kötelező |

Egyedi: (month, number)

## `sessions`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `token_hash` | VARCHAR(64) | PK |
| `user_id` | INTEGER | FK → users.id, kötelező |
| `csrf` | VARCHAR(64) | kötelező |
| `expires` | DATETIME | kötelező |
| `created` | DATETIME | kötelező |

## `staffing_rules`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `position_id` | INTEGER | FK → positions.id, kötelező |
| `shift_type_id` | INTEGER | FK → shift_types.id |
| `weekday` | INTEGER |  |
| `specific_date` | DATE |  |
| `valid_from` | DATE |  |
| `valid_to` | DATE |  |
| `holidays_only` | BOOLEAN | kötelező |
| `min_staff` | INTEGER | kötelező |
| `max_staff` | INTEGER | kötelező |
| `note` | VARCHAR(300) | kötelező |
| `active` | BOOLEAN | kötelező |

## `requests`

| Oszlop | Típus | Megjegyzés |
|---|---|---|
| `id` | INTEGER | PK |
| `employee_id` | INTEGER | FK → employees.id, kötelező |
| `kind` | VARCHAR(20) | kötelező |
| `day` | DATE | kötelező |
| `end_day` | DATE | kötelező |
| `note` | VARCHAR(500) | kötelező |
| `status` | VARCHAR(20) | kötelező |
| `assignment_id` | INTEGER | FK → assignments.id |
| `target_employee` | INTEGER | FK → employees.id |
| `source` | VARCHAR(16) | kötelező |
| `decided_by` | INTEGER | FK → users.id |
| `decided_at` | DATETIME |  |
| `created` | DATETIME | kötelező |

