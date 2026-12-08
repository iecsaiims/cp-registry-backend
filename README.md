# cp_registry: backend

FastAPI + MongoDB API for the ED Chest Pain Registry. Every route is under `/api`.

## Requirements
- Python 3.11+ (tested on 3.13)
- MongoDB 6+

## Setup
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt        # requirements-dev.txt for tests
cp .env.example .env
```

## Configuration (`.env`)
| Variable | Meaning |
|---|---|
| `MONGO_URL` | MongoDB connection string |
| `DB_NAME` | Database name (`cp_registry`) |
| `JWT_SECRET` | Long random string, e.g. `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`. Changing it signs everyone out. |
| `SEED_FACULTY_EMAIL`, `SEED_FACULTY_PASSWORD` | First Faculty account. It's created on startup only if it doesn't exist and must change its password at first login. |
| `CORS_ORIGINS` | Comma-separated site URLs allowed to call the API, e.g. `https://registry.example.org` |
| `STORAGE_BACKEND` | `local` (default) or `s3` |
| `STORAGE_DIR` | Folder for uploads when `local` (default `backend/uploads`). Back it up. |
| `APP_STORAGE_PREFIX` | Key prefix for stored files (default `cp_registry`) |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | Only for `STORAGE_BACKEND=s3`. `S3_ENDPOINT_URL` is for non-AWS providers such as R2 or MinIO. |

## Run
```bash
.venv/bin/uvicorn server:app --reload --port 8001      # development
pm2 start ../ecosystem.config.js --only cp_registry_api   # production
```
Run one process only: startup seeds the Faculty account and syncs the data dictionary (`data/ED_Chest_Pain_Registry_REDCap_Data_Dictionary.csv`) into MongoDB.

Behind a reverse proxy on another machine, set `--forwarded-allow-ips` in `ecosystem.config.js` to the proxy's IP. Client IPs (used for login lockouts) are only taken from `X-Forwarded-For` when it comes from a trusted proxy.

## Tests
These are integration tests against a running API. Use a throwaway database, and export `DB_NAME` so the tests don't write to the one in `.env`:
```bash
.venv/bin/pip install -r requirements-dev.txt
export MONGO_URL=mongodb://localhost:27017 DB_NAME=cp_registry_test
.venv/bin/uvicorn server:app --port 8011 &
.venv/bin/python tests/seed_test_accounts.py
REACT_APP_BACKEND_URL=http://localhost:8011 TEST_API_URL=http://localhost:8011 .venv/bin/python -m pytest tests -q
```

## Files
| File | Contents |
|---|---|
| `server.py` | Routes, startup (indexes, dictionary sync, Faculty seed) |
| `auth.py` | JWT, bcrypt passwords, roles, login lockout |
| `dictionary.py`, `dictionary_patch.py` | Data dictionary parsing, branching/calc logic, added fields |
| `scores.py` | HEART, SVEAT, GRACE, EDACS, TIMI and `DEFAULT_SCORING_CONFIG` |
| `exporter.py` | CSV/XLSX export |
| `pdf_report.py` | Patient PDF report |
| `storage.py` | File storage (local disk or S3) |
