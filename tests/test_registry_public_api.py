"""Public-URL API regression tests (iteration 1 testing agent). Uses /app/memory/test_credentials.md accounts."""
import io
import os
import uuid
import zipfile
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from openpyxl import load_workbook

FE_ENV = dotenv_values(Path(__file__).resolve().parents[2] / "frontend" / ".env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or FE_ENV["REACT_APP_BACKEND_URL"]).rstrip("/") + "/api"
PW = "TestPass#2026"
FAC = "test_faculty@example.com"
USR = "test_user@example.com"


def _login(email, role, pw=PW):
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": pw, "role": role}, timeout=20)
    return r


@pytest.fixture(scope="module")
def hu():
    r = _login(USR, "user")
    if r.status_code != 200:
        pytest.skip(f"user login failed {r.status_code} {r.text}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def hf():
    r = _login(FAC, "faculty")
    if r.status_code != 200:
        pytest.skip(f"faculty login failed {r.status_code} {r.text}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def created(hf):
    ids = {"records": [], "users": []}
    yield ids
    if ids["records"]:
        requests.post(f"{BASE}/records/delete", json={"ids": ids["records"], "confirm": "DELETE"}, headers=hf, timeout=20)
    for uid in ids["users"]:
        requests.patch(f"{BASE}/users/{uid}", json={"active": False}, headers=hf, timeout=20)


# Auth
def test_login_user_and_faculty():
    r = _login(USR, "user")
    assert r.status_code == 200 and r.json()["user"]["role"] == "user"
    r = _login(FAC, "faculty")
    assert r.status_code == 200 and r.json()["user"]["role"] == "faculty"


def test_user_on_faculty_tab_rejected():
    r = _login(USR, "faculty")
    assert r.status_code == 401 and "User Login" in r.json()["detail"]


@pytest.mark.skip(reason="Real owner has already changed the seeded password; avoid failed-login noise on the real account")
def test_seeded_faculty_must_change():
    r = _login("roshmat15@gmail.com", "faculty", "TW1v2tHaSDyfIPMb")
    assert r.status_code == 200, r.text
    assert r.json()["user"].get("must_change_password") is True


def test_no_token_401():
    assert requests.get(f"{BASE}/records", timeout=20).status_code in (401, 403)


# Role enforcement
def test_role_enforcement(hu, hf):
    assert requests.put(f"{BASE}/scoring-config", json={"config": {}}, headers=hu, timeout=20).status_code == 403
    assert requests.get(f"{BASE}/audit", headers=hu, timeout=20).status_code == 403
    assert requests.post(f"{BASE}/export", json={"format": "xlsx"}, headers=hu, timeout=30).status_code == 403
    assert requests.post(f"{BASE}/records/delete", json={"ids": ["x"], "confirm": "DELETE"}, headers=hu, timeout=20).status_code == 403
    assert requests.get(f"{BASE}/users", headers=hu, timeout=20).status_code == 403


# Records: create, save, lock, scores, followups, export
def test_record_flow(hu, hf, created):
    rec = requests.post(f"{BASE}/records", headers=hu, timeout=20).json()
    created["records"].append(rec["id"])
    assert rec["registry_id"].startswith("CPR-2026-") and len(rec["registry_id"]) == 14
    vals = {"elig_adult_cp": "1", "uhid_mrn": "TEST_MRN12345", "age_years": "15"}
    r = requests.put(f"{BASE}/records/{rec['id']}", json={"values": vals, "status": "draft", "version": 1}, headers=hu, timeout=20)
    assert r.status_code == 422, r.text  # age 15 below min
    vals["age_years"] = "68"
    vals.update({"rf_dm": "2", "rf_dm_dur": "5", "sbp_right": "150", "dbp_right": "90", "height_cm": "170", "weight_kg": "72"})
    r = requests.put(f"{BASE}/records/{rec['id']}", json={"values": vals, "status": "draft", "version": 1}, headers=hu, timeout=20)
    assert r.status_code == 200, r.text
    v2 = r.json()["version"]
    got = requests.get(f"{BASE}/records/{rec['id']}", headers=hu, timeout=20).json()
    assert got["rf_dm_dur"] in (5, "5") and got["calc_bmi"] == 24.9
    # masked UHID in list for user, full for faculty
    lu = requests.get(f"{BASE}/records", params={"q": rec["registry_id"]}, headers=hu, timeout=20).json()["items"][0]
    lf = requests.get(f"{BASE}/records", params={"q": rec["registry_id"]}, headers=hf, timeout=20).json()["items"][0]
    assert lu["uhid_mrn"] == "•••345" and lf["uhid_mrn"] == "TEST_MRN12345"
    # user GET single record: is UHID masked? (report only)
    print("USER GET /records/{id} uhid:", got.get("uhid_mrn"))
    # scores save
    r = requests.post(f"{BASE}/records/{rec['id']}/scores", json={"values": {"timi_score": "3", "edacs_score": "12"}, "version": v2}, headers=hu, timeout=20)
    assert r.status_code == 200, r.text
    assert r.json()["timi_score"] in (3, "3")
    r = requests.post(f"{BASE}/records/{rec['id']}/scores", json={"values": {"age_years": "40"}, "version": r.json()["version"]}, headers=hu, timeout=20)
    assert r.status_code == 422
    # follow-ups: required enforced
    r = requests.post(f"{BASE}/records/{rec['id']}/followups", json={"values": {"fu_timepoint": "1"}}, headers=hu, timeout=20)
    assert r.status_code == 422 and "fu_date" in r.json()["detail"]["missing_required"]
    r = requests.post(f"{BASE}/records/{rec['id']}/followups", json={"values": {"fu_timepoint": "1", "fu_date": "2026-02-01", "fu_status": "2"}}, headers=hu, timeout=20)
    assert r.status_code == 200, r.text
    fu = r.json()
    r = requests.put(f"{BASE}/followups/{fu['id']}", json={"values": {"fu_timepoint": "2", "fu_date": "2026-04-01", "fu_status": "2"}, "version": fu["version"]}, headers=hu, timeout=20)
    assert r.status_code == 200 and r.json()["fu_timepoint"] == "2"
    r = requests.put(f"{BASE}/followups/{fu['id']}", json={"values": {"fu_timepoint": "3", "fu_date": "2026-04-01", "fu_status": "2"}, "version": fu["version"]}, headers=hu, timeout=20)
    assert r.status_code == 409
    # xlsx export
    ex = requests.post(f"{BASE}/export", json={"format": "xlsx", "mode": "coded", "include_identifiers": False, "filtered": True,
                                               "filters": {"q": rec["registry_id"]}}, headers=hf, timeout=60)
    assert ex.status_code == 200
    wb = load_workbook(io.BytesIO(ex.content), read_only=True)
    assert wb.sheetnames == ["records", "followups", "serial_ecgs", "data_dictionary"]
    rows = list(wb["records"].iter_rows(values_only=True))
    hdr = rows[0]
    assert len(rows) == 2 and "uhid_mrn" not in hdr and any(h and "___" in h for h in hdr)
    print("records sheet has registry_id column:", "registry_id" in hdr)
    fr = list(wb["followups"].iter_rows(values_only=True))
    assert len(fr) == 2 and fr[0][0] == "registry_id"
    # labelled csv zip
    ex = requests.post(f"{BASE}/export", json={"format": "csv", "mode": "labelled", "include_identifiers": True, "filtered": True,
                                               "filters": {"q": rec["registry_id"]}}, headers=hf, timeout=60)
    z = zipfile.ZipFile(io.BytesIO(ex.content))
    assert sorted(z.namelist()) == ["data_dictionary.csv", "followups.csv", "records.csv", "serial_ecgs.csv"]
    assert b"TEST_MRN12345" in z.read("records.csv")
    aud = requests.get(f"{BASE}/audit", params={"action": "export"}, headers=hf, timeout=20).json()["items"][0]
    assert aud["details"]["format"] == "csv" and aud["user_email"] == FAC


# Accounts
def test_accounts_crud(hf, created):
    email = f"test_acct_{uuid.uuid4().hex[:6]}@example.com"
    r = requests.post(f"{BASE}/users", json={"email": email, "name": "TEST_acct", "role": "user", "password": "TEST_pass12345"}, headers=hf, timeout=20)
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    created["users"].append(uid)
    assert requests.post(f"{BASE}/users", json={"email": email, "name": "x", "role": "user", "password": "TEST_pass12345"}, headers=hf, timeout=20).status_code == 409
    assert requests.patch(f"{BASE}/users/{uid}", json={"active": False}, headers=hf, timeout=20).json()["active"] is False
    assert _login(email, "user", "TEST_pass12345").status_code == 401
    assert requests.patch(f"{BASE}/users/{uid}", json={"active": True}, headers=hf, timeout=20).json()["active"] is True
    assert requests.post(f"{BASE}/users/{uid}/reset-password", json={"password": "TEST_newpass999"}, headers=hf, timeout=20).status_code == 200
    r = _login(email, "user", "TEST_newpass999")
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True


# Scoring config
def test_scoring_config_roundtrip(hf):
    cur = requests.get(f"{BASE}/scoring-config", headers=hf, timeout=20).json()["config"]
    bad = requests.put(f"{BASE}/scoring-config", json={"config": {"sveat": {"risk_bands": [{"min": "x", "max": 1, "label": "a"}]}}}, headers=hf, timeout=20)
    assert bad.status_code == 422
    r = requests.put(f"{BASE}/scoring-config", json={"config": cur}, headers=hf, timeout=20)
    assert r.status_code == 200
