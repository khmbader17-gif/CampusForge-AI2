# CampusForge AI API

Interactive reference: `https://<your-domain>/api/reference`. All endpoints are under `/api`.
Sessions use an http-only cookie. Every `POST`, `PUT`, `PATCH` and `DELETE` must send the header `X-Requested-With: CampusForge`.
Errors return `{"detail": {"code": "...", "message": "..."}}`.

## Accounts
| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/version` | anyone | `{client, engine}`: the ETag of the web client the server serves now; an open page that sees it change (an automatic deploy) offers to reload |
| GET | `/healthz` | anyone | `{ok, engine, database}`; `database` is `ok` or `temporary` (see `/api/config`). Render's health check and the keep-awake workflow use it |
| GET | `/api/config` | anyone | Institution name, sign-up rules, whether the AI features and web search are enabled (`webSearch` turns false for an hour when the organisation refused web search), and `db`: `ok`, or `temporary` when the database could not be reached at start-up and the server runs on a temporary SQLite copy |
| POST | `/api/auth/register` | anyone | `{email, password, name, institution?, country?}`. Domain rules apply. Returns `{user}` or `{pending: true}` |
| POST | `/api/auth/login` | anyone | `{email, password}`. Codes: `bad_credentials`, `pending`, `suspended`, `too_many_attempts` |
| POST | `/api/auth/logout` | signed in | Ends the session |
| POST | `/api/auth/password` | signed in | `{current, new}` |
| GET | `/api/me` | signed in | Current account |
| GET | `/api/users/profiles?ids=a,b` | signed in | Names; administrators and supervisors with `submissions` see anyone, others only themselves |
| GET | `/api/admin/users` | admin, `students` | All accounts; a supervisor with `students` gets student accounts (`ideas`, `student`) only |
| POST | `/api/admin/users` | admin, `students` | `{email, name, password, role, permissions?}`; `permissions` only for `supervisor` (codes `bad_permission`, `not_supervisor`). Supervisors create student accounts only |
| PATCH | `/api/admin/users/{id}` | admin, `students` | `{role?, status?, name?, permissions?}`; the last active administrator cannot be removed. Supervisors change student accounts only, to student roles, and never permissions. A role change resets permissions to the default set |
| POST | `/api/admin/users/{id}/password` | admin, `students` | `{password}`: a new temporary password; the account's other sessions end. Supervisors reach student accounts only |

Roles: `ideas` (a student who can only write and send ideas; every new student account, unless the students' page gives new accounts the role `student`), `student` (the whole platform), `supervisor` (what an administrator allows), `admin`.
Every account object carries `permissions`, the list it may use: all of them for `admin`; `projects`, `ai`, `discover`, `sustain` for `student`; none for `ideas`; for `supervisor` the saved choice, or the default set `projects`, `ai`, `discover`, `sustain`, `ideas_view`, `ideas_review`, `submissions` when none is saved.
Permissions: `projects`, `ai`, `discover`, `sustain`, `ideas_view`, `ideas_review`, `ideas_delete`, `submissions`, `student_page`, `students`, `catalog`. `ai`, `discover` and `sustain` add `projects`; `ideas_review` and `ideas_delete` add `ideas_view`. A request outside the account's permissions answers `403` with the code `no_permission`.
An `ideas` account can use only `/api/me`, `/api/auth/*` and the students' page below; every other endpoint answers `403` with the code `ideas_only`.

## Students' page
| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/ideas/page` | signed in | `{open, message}`: whether ideas are accepted and the message students see |
| GET | `/api/ideas/mine` | signed in | The account's own ideas, newest first, with `status`, `reply`, `createdAt`, `reviewedAt` |
| POST | `/api/ideas` | students (`ideas`, `student`) | `{title, description}`: 3 to 160 and 20 to 6000 characters. Codes: `bad_title`, `bad_description`, `ideas_closed`, `too_many_ideas` (10 a day) |
| GET | `/api/admin/ideas` | `ideas_view` | Every idea with its `author`, and the page settings `{open, message, signup, newRole, saved}` |
| PATCH | `/api/admin/ideas/{id}` | `ideas_review` | `{status?, reply?}`; `status` is `new`, `review`, `accepted`, `changes` or `declined` |
| DELETE | `/api/admin/ideas/{id}` | `ideas_delete` | Deletes an idea |
| PUT | `/api/admin/student-page` | `student_page` | `{open, message, signup, newRole?}`; `signup` is `open` (students sign up and sign in at once), `approve` (an administrator approves) or `closed` (only administrators create accounts); `newRole` is the role of every new account: `ideas` (the default) or `student` (the whole platform, for a fair's judges; code `bad_role` otherwise). Until it is first saved, `ALLOW_SIGNUP` and `AUTO_APPROVE_SIGNUPS` apply |

`GET /students` serves the web client, which shows the students' sign-in page and, after sign-in, only the idea page. Administrators and supervisors who open it see a preview with sending turned off.

## Document store
The web client keeps its data as JSON documents. Access rules are enforced on the server.
| Path | Read | Write |
|---|---|---|
| `data/users/<id>/<doc>` | that person | that person (project documents `p_*` need `projects`) |
| `submissions/<id>` | that person, accounts with `submissions` | that person |
| `org/catalog`, `org/categories` | everyone signed in | administrators and supervisors with `catalog` |

`GET /api/store?collection=<path>`, `GET /api/store/doc?path=<path>`, `PUT /api/store/doc?path=<path>` with `{data}`, `DELETE /api/store/doc?path=<path>`.
Administrators and supervisors with `catalog` edit the shared catalog through `data/users/<their id>/catalog`; other accounts edit a private copy there. A catalog document carries `version` (currently 3); at start-up the server upgrades every saved older catalog and category list, keeping all edits and adding the parts, capability keys and categories added since. Each submitted project receives a `serverCheck` computed by the Python FGAR engine. A project may carry `salvage`, a list of salvaged parts (ids starting with `S-`); the server checks each one and adds it to the catalog for that project only, ignoring any part whose capabilities or tags are not already in the catalog. The engine endpoints below do the same.

## FGAR engine
These endpoints need `projects`.
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/engine/validate` | `{project, config?}` | Validity, violations (V1 to V6), metrics |
| POST | `/api/engine/analyze` | `{project}` | Gap summary, per-function and per-component states, cycles |
| POST | `/api/engine/event` | `{project, changes:[{res, to}]}` | Audit trail, changed and examined nodes, and a check against full recomputation |
| POST | `/api/engine/reconfigure` | `{project, mode?, weights?, top?}` | Ranked valid configurations, rejected samples, unresolved requirements |
| POST | `/api/engine/parse` | `{text}` | Offline extraction of functions, budget and deadline |

## AI services
`POST /api/ai/json` with `{prompt, tier, purpose, require_web}` streams plain text. `purpose` is `discovery`, `parts`, `extract`, `sustain`, `inspire`, `novelty`, `idea` or `generic`; discovery, parts, inspire, novelty (the search for a feature that similar work does not offer) and idea (a new idea that differs from the works a discovery found) use live web search when enabled. With `require_web: true` (global discovery and its new idea) a web-search purpose is answered with live web search or not at all: when web search is off the request answers `409` with `web_setting_off` (`CLAUDE_WEB_SEARCH` is off) or `web_search_disabled` (the organisation behind the key refused it in the last hour) before it counts against any limit, and a refusal during the request arrives in-band as `web_search_disabled` instead of an answer from the model's memory. Errors after streaming has started arrive in-band as `\u0000CF-ERROR:<code>`. When the answer used web search, the stream ends with `\u0000CF-SOURCES:` followed by a JSON list of `{url, title}`: every page the web search tool returned and every page the answer cited. The web client strips this trailer and shows a link from the answer only when it matches one of those pages (the same address, the same document such as an arXiv paper, a DOI, a patent, a GitHub repository or a video, or a title found in a returned page); the rest are marked "Not verified" and their links are hidden.
Each purpose needs a permission: `discovery`, `novelty` and `idea` need `discover`; `sustain` and `inspire` need `sustain`; `parts`, `extract` and `generic` need `ai`.

Limits: each account may make `AI_DAILY_LIMIT` requests in 24 hours and the whole platform `AI_DAILY_TOTAL` (0: no limit); an administrator's saved choice (below) replaces both. Over a limit, the request answers `429` with the code `daily_limit` (the account) or `daily_total` (the platform). Requests the AI service refused do not count. Without a key the request answers `503 sampling_disabled`.
Failure codes, in-band or as `detail.code`: `key_rejected` (the key is wrong, revoked or expired), `no_credit` (no credit, a billing problem or a spend limit), `permission_denied`, `model_unavailable`, `rate_limited`, `overloaded`, `timeout`, `network`, `too_large`, `bad_request`, `failed`.
When the organisation behind the key has web search turned off, a web-search purpose without `require_web` is answered without it (and without the trailer, so the client marks the results Not checked), and for the next hour the server does not ask for web search (`/api/config` says `webSearch: false`); a web-search test that works turns it back on.
While nothing else is sent (a web search is running), the stream carries `\u0000CF-HB\u0000` every `AI_HEARTBEAT_SECONDS` (15) seconds, so proxies never close it as idle; clients remove it. The response is sent with `Cache-Control: no-store, no-transform`.

### The AI connection (administrators)
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/admin/ai` | `{configured, sdk, keyHint, models, webSearch: {setting, active, tool, maxUses, offFor, offReason}, lastOk, lastError, lastCheck, limits: {perUser, total, saved}, usage: {day, month}}`. `keyHint` is the last four characters of the key; the key itself is never sent. Each usage period gives `requests`, `ok`, `inputTokens`, `outputTokens`, `webSearches`, `accounts`, `errors` (by code) and `purposes` |
| POST | `/api/admin/ai/check` | `{web}`: one very short request with the default model and, when `web` is true, one with a single web search. Returns `{ok, code?, detail?, ms, model, web?: {ok, code?, results, searches, ms}}`; at most 12 tests in 15 minutes |
| PUT | `/api/admin/ai/limits` | `{perUser, total}`: whole numbers from 0 (no limit) to 100000, applied at once and kept in the database |
