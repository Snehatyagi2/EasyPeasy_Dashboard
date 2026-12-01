# EduTrack

EduTrack is a Flask-based student attendance, performance, fee, and analytics dashboard with teacher and student/parent access.

**Live App:** https://edutrack-p23q.onrender.com

- **Android (Chrome):** Open the live link -> `⋮` -> **Install app** (or package as an `.apk` with [PWABuilder](https://www.pwabuilder.com)).
- **iOS (Safari):** Open the live link -> **Share** -> **Add to Home Screen**.

## Local Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python seed_data.py
python app.py
```

Open `http://localhost:5000`.

For local development only, the app falls back to `teacher` / `admin123` when no teacher password environment variable is set.

## Production Environment Variables

Set these before deploying:

```bash
FLASK_ENV=production
SECRET_KEY=replace-with-a-long-random-secret
TEACHER_USER=teacher
TEACHER_PASS=replace-with-a-strong-password
ADMIN_USER=admin
ADMIN_PASS=replace-with-a-strong-admin-password
DATABASE_URL=postgresql://user:password@host:5432/edutrack
```

`ADMIN_PASS_HASH` and `TEACHER_PASS_HASH` are also supported. If a hash and plain secret are both set for the same account, the hash is used.

Generate a password hash with:

```bash
python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash('your-password-here'))"
```

## Deploy On Render

1. Push this project to GitHub.
2. Create a new Render Blueprint from `render.yaml`.
3. Set `TEACHER_PASS` as a secret value in Render.
4. Deploy.

The included `render.yaml` provisions a managed PostgreSQL database and injects `DATABASE_URL` into the web service.

## Database

EduTrack supports two database modes:

- SQLite: used when `DATABASE_URL` is not set. This is best for local development and small demos.
- PostgreSQL: used when `DATABASE_URL` is set. This is the recommended production backend.

For local PostgreSQL testing, set `DATABASE_URL` before running:

```bash
set DATABASE_URL=postgresql://user:password@localhost:5432/edutrack
python app.py
```

On PowerShell:

```powershell
$env:DATABASE_URL="postgresql://user:password@localhost:5432/edutrack"
python app.py
```

## Staff Accounts

On first startup, EduTrack creates an administrator account from `ADMIN_USER` / `ADMIN_PASS`. If those are missing, it uses the teacher credentials for local development.

Admin-only APIs:

- `GET /api/users` lists staff accounts.
- `POST /api/users` creates an `admin` or `teacher` user with a hashed password.
- `PUT /api/users/<id>` updates name, role, and active status.
- `PUT /api/users/<id>/password` resets a staff password.
- `GET /api/audit-logs` reviews recent sensitive changes.

Logged-in staff can change their own password with `POST /api/auth/change-password`.

## Privacy And Compliance

The app includes a starter privacy page at `/privacy`, audit logs for key actions, and CSV export endpoints. For a paid product, add a reviewed privacy policy, data-processing agreement, retention policy, backup policy, and region-specific student-data compliance checks.

## Production Notes

This version is deployable for a small pilot. For a broader commercial launch, the next major upgrade should be PostgreSQL, email-based password recovery, automated tests, subscription billing, and stronger student-data compliance workflows.
