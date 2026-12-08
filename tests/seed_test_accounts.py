"""Create the accounts the integration tests log in with. NEVER run against a production database.

Usage: cd backend && MONGO_URL=... DB_NAME=... python tests/seed_test_accounts.py
"""
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auth  # noqa: E402

PASSWORD = "TestPass#2026"
ACCOUNTS = [("test_faculty@example.com", "faculty"), ("test_user@example.com", "user")]

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
for email, role in ACCOUNTS:
    db.users.update_one({"email": email}, {"$setOnInsert": {
        "id": uuid.uuid4().hex, "email": email, "name": email, "role": role,
        "password_hash": auth.hash_password(PASSWORD), "active": True, "must_change_password": False,
        "created_at": datetime.now(timezone.utc).isoformat(), "created_by": "test-seed"}}, upsert=True)
print(f"Seeded {len(ACCOUNTS)} test accounts in {os.environ['DB_NAME']}")
