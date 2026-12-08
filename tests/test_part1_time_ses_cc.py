# Part 1 change request v2: time rules, future times, SES, chief complaints, PMH unknowns, export columns
import csv
import io
import os
import zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
PW = "TestPass#2026"
IST = ZoneInfo("Asia/Kolkata")


def _login(email, role):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PW, "role": role}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.text}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def ctx():
    fac = _login("test_faculty@example.com", "faculty")
    usr = _login("test_user@example.com", "user")
    orig_cfg = requests.get(f"{API}/scoring-config", headers=fac, timeout=20).json()["config"]
    created = []
    yield {"fac": fac, "usr": usr, "created": created, "orig_cfg": orig_cfg}
    requests.put(f"{API}/scoring-config", json={"config": orig_cfg}, headers=fac, timeout=20)
    if created:
        requests.post(f"{API}/records/delete", json={"ids": created, "confirm": "DELETE"}, headers=fac, timeout=20)


def _new(ctx):
    r = requests.post(f"{API}/records", headers=ctx["usr"], timeout=20)
    assert r.status_code == 200, r.text
    rec = r.json()
    ctx["created"].append(rec["id"])
    return rec


def _put(ctx, rec, vals, status="draft"):
    return requests.put(f"{API}/records/{rec['id']}", json={"values": vals, "status": status, "version": rec["version"]},
                        headers=ctx["usr"], timeout=20)


def ist(minutes_ago):
    return (datetime.now(IST) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M")


BASE = {"elig_adult_cp": "1"}


# Dictionary: order, time_rules, removed fields
def test_dictionary_structure(ctx):
    d = requests.get(f"{API}/dictionary", headers=ctx["usr"], timeout=20).json()
    names = [f["name"] for f in d["fields"]]
    forms = [f["name"] for f in d["forms"]]
    assert forms[:4] == ["admin_temporal", "demographics", "risk_factors_pmh", "symptom_phenotype"]
    for gone in ("waist_cm", "chief_complaint", "occupation_activity"):
        assert gone not in names
    for new in ("cc", "cc_1_dur_min", "cc_primary", "cc_other_text", "occupation_type", "calc_ses_class",
                "family_income_monthly_inr", "physical_activity_level", "pmh_prior_mi_date_unk", "pmh_base_creat_na", "home_meds_other"):
        assert new in names, new
    assert isinstance(d["time_rules"], list) and len(d["time_rules"]) > 20
    by = {f["name"]: f for f in d["fields"]}
    assert [c["code"] for c in by["pmh_prior_mi"]["choices"]] == ["1", "0", "99"]


# Future datetime
def test_future_datetime_422(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "ts_door_triage": ist(-60)})
    assert r.status_code == 422, r.text
    errs = r.json()["detail"]["errors"]
    assert any(e["field"] == "ts_door_triage" and "future" in e["message"] for e in errs)


def test_one_minute_future_allowed(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "ts_door_triage": ist(-1)})
    assert r.status_code == 200, r.text


def test_future_date_only_422(ctx):
    rec = _new(ctx)
    tomorrow = (datetime.now(IST) + timedelta(days=1)).strftime("%Y-%m-%d")
    r = _put(ctx, rec, {**BASE, "pmh_prior_mi": "1", "pmh_prior_mi_date": tomorrow})
    assert r.status_code == 422, r.text


# Chronology rules with messages naming the conflict
@pytest.mark.parametrize("vals,field,needle", [
    ({"ts_door_triage": ist(120), "ts_fmc": ist(60)}, "ts_door_triage", "cannot be before"),
    ({"ts_door_triage": ist(120), "ts_first_ecg": ist(180)}, "ts_first_ecg", "cannot be before"),
    ({"ts_door_triage": ist(200), "ts_trop_draw_0h": ist(100), "ts_trop_res_0h": ist(150)}, "ts_trop_res_0h", "cannot be before"),
    ({"ts_fmc": ist(200), "ts_door_triage": ist(150), "ts_cath_activate": ist(250)}, "ts_cath_activate", "cannot be before"),
])
def test_chronology_rejected(ctx, vals, field, needle):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, **vals})
    assert r.status_code == 422, r.text
    errs = r.json()["detail"]["errors"]
    hit = [e for e in errs if e["field"] == field]
    assert hit and needle in hit[0]["message"] and "(" in hit[0]["message"], errs


def test_first_ecg_message_names_triage(ctx):
    rec = _new(ctx)
    door = ist(120)
    r = _put(ctx, rec, {**BASE, "ts_door_triage": door, "ts_first_ecg": ist(180)})
    msg = [e for e in r.json()["detail"]["errors"] if e["field"] == "ts_first_ecg"][0]["message"]
    assert "ECG" in msg and "Triage" in msg and door[11:16] in msg, msg


def test_cath_before_door_needs_stemi_alert(ctx):
    rec = _new(ctx)
    vals = {**BASE, "ts_fmc": ist(300), "ts_cath_activate": ist(250), "ts_door_triage": ist(200)}
    r = _put(ctx, rec, vals)
    assert r.status_code == 422 and any(e["field"] == "ts_cath_activate" for e in r.json()["detail"]["errors"])
    r2 = _put(ctx, rec, {**vals, "prehosp_ecg": "1"})
    assert r2.status_code == 200, r2.text


def test_prior_mi_after_onset_rejected(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "ts_symptom_onset": ist(60 * 24 * 3), "pmh_prior_mi": "1",
                        "pmh_prior_mi_date": (datetime.now(IST) - timedelta(days=1)).strftime("%Y-%m-%d")})
    assert r.status_code == 422
    assert any(e["field"] == "pmh_prior_mi_date" for e in r.json()["detail"]["errors"])


# Date unknown / creatinine N/A
def test_date_unknown_and_creat_na(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "pmh_prior_mi": "1", "pmh_prior_mi_date_unk": ["1"], "pmh_ckd": "2", "pmh_base_creat_na": ["1"]})
    assert r.status_code == 200, r.text
    g = requests.get(f"{API}/records/{rec['id']}", headers=ctx["usr"], timeout=20).json()
    assert g["pmh_prior_mi_date_unk"] == ["1"] and g["pmh_prior_mi_date"] in (None, "")
    assert g["pmh_base_creat_na"] == ["1"] and g["pmh_base_creat"] in (None, "")


# Chief complaint
def test_cc_primary_must_be_ticked(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "cc": ["1"], "cc_primary": "2"})
    assert r.status_code == 422
    assert any(e["field"] == "cc_primary" for e in r.json()["detail"]["errors"])


def test_cc_export_columns(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "cc": ["1", "2"], "cc_1_dur_min": "120", "cc_2_dur_min": "1440", "cc_primary": "1"})
    assert r.status_code == 200, r.text
    e = requests.post(f"{API}/export", json={"format": "csv", "mode": "coded"}, headers=ctx["fac"], timeout=60)
    assert e.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(e.content))
    rows = list(csv.reader(io.StringIO(z.read("records.csv").decode("utf-8-sig"))))
    h = rows[0]
    assert "waist_cm" not in h and "chief_complaint" not in h
    for c in ["cc_%d" % i for i in range(1, 9)] + ["cc_1_dur_min", "cc_primary", "cc_other_text"]:
        assert c in h, c
    row = next(x for x in rows[1:] if x[h.index("registry_id")] == rec["registry_id"]) if "registry_id" in h else None
    assert row is not None
    assert row[h.index("cc_1")] == "1" and row[h.index("cc_2")] == "1" and row[h.index("cc_3")] == "0"
    assert row[h.index("cc_1_dur_min")] in ("120", "120.0") and row[h.index("cc_2_dur_min")] in ("1440", "1440.0")
    assert row[h.index("cc_primary")] == "1"


# SES
def test_ses_class_with_and_without_bands(ctx):
    fac = ctx["fac"]
    cfg = dict(ctx["orig_cfg"])
    cfg["ses"] = {"income_bands": []}
    assert requests.put(f"{API}/scoring-config", json={"config": cfg}, headers=fac, timeout=20).status_code == 200
    rec = _new(ctx)
    vals = {**BASE, "education_level": "6", "occupation_type": "10", "family_income_monthly_inr": "250000"}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200 and r.json().get("calc_ses_class") in (None, "")
    bands = [{"points": p, "min_inr": m} for p, m in [(12, 200000), (10, 100000), (6, 75000), (4, 50000), (3, 30000), (2, 10000), (1, 0)]]
    cfg["ses"] = {"income_bands": bands}
    assert requests.put(f"{API}/scoring-config", json={"config": cfg}, headers=fac, timeout=20).status_code == 200
    r2 = _put(ctx, r.json(), vals)
    assert r2.status_code == 200, r2.text
    assert r2.json()["calc_ses_class"] == "Upper (28)", r2.json()["calc_ses_class"]
