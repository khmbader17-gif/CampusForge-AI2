# Database schema (PostgreSQL)

Tables are created automatically when the server starts.

| Table | Columns | Notes |
|---|---|---|
| `users` | `id` (uuid), `email` (unique), `name`, `password_hash` (scrypt), `role` (`ideas`: a student who only sends ideas, `student`: the whole platform, `supervisor`, `admin`), `status` (`active`, `pending`, `suspended`), `institution`, `country`, `permissions` (JSONB list, supervisors only; null means the default set), `created_at`, `last_login` | A database from an earlier version gains `permissions` at start-up |
| `sessions` | `token_hash` (HMAC-SHA256 of the cookie token), `user_id`, `created_ts`, `expires_ts` | The raw token is never stored |
| `documents` | `path` (primary key), `collection`, `doc_id`, `owner_id`, `data` (JSONB), `version`, `updated_at` | Projects, preferences, catalogs and submissions |
| `ideas` | `id` (uuid), `author_id`, `title`, `description`, `status` (`new`, `review`, `accepted`, `changes`, `declined`), `reply`, `created_ts`, `reviewed_ts`, `reviewed_by` | Ideas students send from the students' page, and the review |
| `audit_log` | `id`, `at_ts`, `user_id`, `action`, `detail` (JSONB) | Registrations, sign-ins, submissions, ideas and reviews, catalog, students' page and account changes |
| `ai_requests` | `id`, `at_ts`, `user_id`, `purpose`, `model`, `input_tokens`, `output_tokens`, `web_searches`, `ok` | Usage and the daily limit per person |

A project document (`data/users/<id>/p_<project id>`) holds functions, components, the original and current configuration, status overrides, history and any global discovery results. The shared reference catalog is `org/catalog`, and the students' page settings (accepting ideas, the message to students, who creates accounts) are `org/student_page`.

Backup: `docker compose exec db pg_dump -U campusforge campusforge > backup.sql`
Restore: `docker compose exec -T db psql -U campusforge campusforge < backup.sql`
