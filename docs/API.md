# CampusForge AI API

Interactive reference: `https://<your-domain>/api/reference`. All endpoints are under `/api`.
Sessions use an http-only cookie. Every `POST`, `PUT`, `PATCH` and `DELETE` must send the header `X-Requested-With: CampusForge`.
Errors return `{"detail": {"code": "...", "message": "..."}}`.

## Accounts
| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/config` | anyone | Institution name, sign-up rules, whether Claude and web search are enabled |
| POST | `/api/auth/register` | anyone | `{email, password, name, institution?, country?}`. Domain rules apply. Returns `{user}` or `{pending: true}` |
| POST | `/api/auth/login` | anyone | `{email, password}`. Codes: `bad_credentials`, `pending`, `suspended`, `too_many_attempts` |
| POST | `/api/auth/logout` | signed in | Ends the session |
| POST | `/api/auth/password` | signed in | `{current, new}` |
| GET | `/api/me` | signed in | Current account |
| GET | `/api/users/profiles?ids=a,b` | signed in | Names; staff see anyone, students only themselves |
| GET | `/api/admin/users` | admin | All accounts |
| POST | `/api/admin/users` | admin | `{email, name, password, role}` |
| PATCH | `/api/admin/users/{id}` | admin | `{role?, status?, name?}`; the last active administrator cannot be removed |
| POST | `/api/admin/users/{id}/password` | admin | `{password}`: a new temporary password; the account's other sessions end |

Roles: `ideas` (a student who can only write and send ideas; every new student account), `student` (the whole platform), `supervisor`, `admin`.
An `ideas` account can use only `/api/me`, `/api/auth/*` and the students' page below; every other endpoint answers `403` with the code `ideas_only`.

## Students' page
| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/ideas/page` | signed in | `{open, message}`: whether ideas are accepted and the message students see |
| GET | `/api/ideas/mine` | signed in | The account's own ideas, newest first, with `status`, `reply`, `createdAt`, `reviewedAt` |
| POST | `/api/ideas` | students (`ideas`, `student`) | `{title, description}`: 3 to 160 and 20 to 6000 characters. Codes: `bad_title`, `bad_description`, `ideas_closed`, `too_many_ideas` (10 a day) |
| GET | `/api/admin/ideas` | supervisor, admin | Every idea with its `author`, and the page settings `{open, message, signup, saved}` |
| PATCH | `/api/admin/ideas/{id}` | supervisor, admin | `{status?, reply?}`; `status` is `new`, `review`, `accepted`, `changes` or `declined` |
| DELETE | `/api/admin/ideas/{id}` | admin | Deletes an idea |
| PUT | `/api/admin/student-page` | admin | `{open, message, signup}`; `signup` is `open` (students sign up and sign in at once), `approve` (an administrator approves) or `closed` (only administrators create accounts). Until it is first saved, `ALLOW_SIGNUP` and `AUTO_APPROVE_SIGNUPS` apply |

`GET /students` serves the web client, which shows the students' sign-in page and, after sign-in, only the idea page. Administrators and supervisors who open it see a preview with sending turned off.

## Document store
The web client keeps its data as JSON documents. Access rules are enforced on the server.
| Path | Read | Write |
|---|---|---|
| `data/users/<id>/<doc>` | that person | that person |
| `submissions/<id>` | that person, supervisors, administrators | that person |
| `org/catalog`, `org/categories` | everyone signed in | administrators |

`GET /api/store?collection=<path>`, `GET /api/store/doc?path=<path>`, `PUT /api/store/doc?path=<path>` with `{data}`, `DELETE /api/store/doc?path=<path>`.
Administrators edit the shared catalog through `data/users/<their id>/catalog`. A catalog document carries `version` (currently 3); at start-up the server upgrades every saved older catalog and category list, keeping all edits and adding the parts, capability keys and categories added since. Each submitted project receives a `serverCheck` computed by the Python FGAR engine. A project may carry `salvage`, a list of salvaged parts (ids starting with `S-`); the server checks each one and adds it to the catalog for that project only, ignoring any part whose capabilities or tags are not already in the catalog. The engine endpoints below do the same.

## FGAR engine
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/engine/validate` | `{project, config?}` | Validity, violations (V1 to V6), metrics |
| POST | `/api/engine/analyze` | `{project}` | Gap summary, per-function and per-component states, cycles |
| POST | `/api/engine/event` | `{project, changes:[{res, to}]}` | Audit trail, changed and examined nodes, and a check against full recomputation |
| POST | `/api/engine/reconfigure` | `{project, mode?, weights?, top?}` | Ranked valid configurations, rejected samples, unresolved requirements |
| POST | `/api/engine/parse` | `{text}` | Offline extraction of functions, budget and deadline |

## Claude
`POST /api/ai/json` with `{prompt, tier, purpose}` streams plain text. `purpose` is `discovery`, `parts`, `extract`, `sustain`, `inspire`, `novelty` or `generic`; discovery, parts, inspire and novelty (the search for a feature that similar work does not offer) use live web search when enabled. Errors after streaming has started arrive in-band as `\u0000CF-ERROR:<code>`.
