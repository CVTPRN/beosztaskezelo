# API-dokumentáció

Az élő, interaktív OpenAPI/Swagger dokumentáció a futó alkalmazásban: `/docs` (ReDoc: `/redoc`, séma: `/openapi.json`).

Hitelesítés: `POST /api/login` session cookie-t (`beosztas_session`, HttpOnly, SameSite=Strict) és CSRF tokent ad; minden nem-GET kérésnél kötelező az `X-CSRF-Token` fejléc. Minden kérésnél ellenőrzött a felhasználó és a munkavállaló aktív státusza. Szerepkörök: `staff` < `manager` < `admin`.

Hibaformátum: `{"detail": "magyar üzenet", "status": 409, "violations": [...]}` – szabálysértésnél a `violations` lista a szabálymotor kimenete (`code`, `severity`: hard/soft/info, `message`).

## Hitelesítés

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/health` | Health |
| POST | `/api/login` | Login |
| GET | `/api/session` | Session |
| POST | `/api/logout` | Logout |
| POST | `/api/password` | Change Password |

## Szervezet és konfiguráció

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/org` | Org |
| PUT | `/api/department` | Update Department |
| POST | `/api/sections` | Create Section |
| PUT | `/api/sections/{id}` | Update Section |
| GET | `/api/positions` | Positions |
| POST | `/api/positions` | Create Position |
| PUT | `/api/positions/{id}` | Update Position |
| GET | `/api/competencies` | Competencies |
| POST | `/api/competencies` | Create Competency |
| PUT | `/api/competencies/{id}` | Update Competency |
| POST | `/api/shift-types` | Create Shift Type |
| PUT | `/api/shift-types/{id}` | Update Shift Type |
| GET | `/api/staffing-rules` | Staffing Rules |
| POST | `/api/staffing-rules` | Create Staffing |
| PUT | `/api/staffing-rules/{id}` | Update Staffing |
| DELETE | `/api/staffing-rules/{id}` | Delete Staffing |
| GET | `/api/holidays` | Holidays |
| POST | `/api/holidays` | Create Holiday |
| DELETE | `/api/holidays/{id}` | Delete Holiday |
| GET | `/api/org/stats` | Org Stats |

## Munkavállalók

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/employees` | Employees |
| POST | `/api/employees` | Create Employee |
| PUT | `/api/employees/{id}` | Update Employee |
| GET | `/api/accounts` | Accounts |
| POST | `/api/accounts` | Create Account |
| PUT | `/api/accounts/{id}` | Update Account |
| GET | `/api/hour-frames` | Hour Frames |
| PUT | `/api/hour-frames/{employee_id}/{month}` | Set Hour Frame |
| DELETE | `/api/hour-frames/{employee_id}/{month}` | Delete Hour Frame |

## Munkarendi szabályok és optimalizálás

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/config/{kind}` | Get Config |
| PUT | `/api/config/{kind}` | Save Config |
| GET | `/api/config/{kind}/history` | Config History |

## Beosztás

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/schedule` | Schedule |
| GET | `/api/my-assignments` | My Assignments |
| GET | `/api/schedule/{month}/issues` | Issues |
| GET | `/api/schedule/{month}/hours` | Month Hours |
| GET | `/api/my-hours` | My Hours |
| POST | `/api/assignments/validate` | Validate Assignment |
| POST | `/api/assignments` | Add Assignment |
| PATCH | `/api/assignments/{id}` | Patch Assignment |
| DELETE | `/api/assignments/{id}` | Delete Assignment |
| POST | `/api/schedule/{month}/lock` | Lock Many |
| POST | `/api/assignments/{id}/reassign` | Reassign |
| GET | `/api/schedule/{month}/versions` | Versions |
| POST | `/api/schedule/{month}/versions` | Save Version |
| GET | `/api/versions/{id}` | Version Detail |
| POST | `/api/versions/{id}/restore` | Restore Version |
| POST | `/api/months/{month}/approve` | Approve |
| PUT | `/api/months/{month}` | Month State |
| DELETE | `/api/schedule/{month}/assignments` | Clear Month |

## Beosztásgenerálás

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/generation/{month}/feasibility` | Feasibility |
| POST | `/api/generation/{month}/runs` | Start Run |
| GET | `/api/generation/{month}/runs` | List Runs |
| GET | `/api/generation/runs/{id}` | Get Run |
| POST | `/api/generation/runs/{id}/apply` | Apply Run |

## Beosztásigények

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/wishes/{month}` | My Wishes |
| PUT | `/api/wishes/{month}` | Put My Wishes |
| GET | `/api/wishes/{month}/employees/{employee_id}` | Employee Wishes |
| PUT | `/api/wishes/{month}/employees/{employee_id}` | Put Employee Wishes |
| GET | `/api/wishes/{month}/status` | Wishes Status |
| GET | `/api/preferences/{month}` | Preference Get |
| PUT | `/api/preferences/{month}` | Preference Put |

## Kérelmek és műszakátadás

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/requests` | List Requests |
| POST | `/api/requests` | Create Request |
| PUT | `/api/requests/{id}` | Decide |
| POST | `/api/offers/{id}/claim` | Claim |

## Vezetői dashboard és riportok

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/reports/{month}` | Report |
| GET | `/api/reports/{month}/export.xlsx` | Export Xlsx |
| GET | `/api/reports/{month}/schedule.pdf` | Export Schedule Pdf |
| GET | `/api/reports/{month}/report.pdf` | Export Report Pdf |

## Áttekintés, értesítések, dokumentumok

| Metódus | Útvonal | Leírás |
|---|---|---|
| GET | `/api/summary` | Summary |
| GET | `/api/notifications` | Notifications |
| POST | `/api/notifications/read` | Read All |
| POST | `/api/notifications/{id}/read` | Read One |
| GET | `/api/documents` | Documents |
| POST | `/api/documents` | Create Document |
| POST | `/api/documents/{id}/ack` | Acknowledge |
| GET | `/api/devices` | Devices |
| PUT | `/api/devices/{id}` | Update Device |
| GET | `/api/evaluations` | Evaluations |
| POST | `/api/evaluations` | Evaluate |
| PUT | `/api/evaluations/{id}/share` | Share Evaluation |
| GET | `/api/audit` | Audit Log |

