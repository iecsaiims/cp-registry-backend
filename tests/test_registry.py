"""Acceptance tests for ED Chest Pain Registry. Run: cd backend && python -m pytest tests -q"""
import csv
import io
import os
import sys
import uuid
import zipfile
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dictionary as dd  # noqa: E402
import exporter  # noqa: E402
import scores as sc  # noqa: E402

API = os.environ.get("TEST_API_URL", "http://localhost:8001") + "/api"


# 1. Parser
def test_parser_counts():
    csv_fields = dd.parse_csv()
    # 217 original + patient_name, chief_complaint_other, cag_findings, pocus_mech_complication (added on request)
    assert len(csv_fields) == 221
    assert len({f["form"] for f in csv_fields}) == 11
    assert sum(1 for f in csv_fields if f["section_header"]) == 21
    by = {f["name"]: f for f in csv_fields}
    assert not by["ts_ed_disp"]["required"]
    assert by["cag_performed"]["form"] == "disposition_diagnosis"
    assert {"code": "8", "label": "Other"} in by["chief_complaint"]["choices"]  # raw CSV; v2 patch replaces it with cc
    calcs = {f["name"] for f in csv_fields if f["type"] == "calc"}
    assert calcs == {"calc_door_to_ecg", "calc_door_to_wire", "calc_bmi", "calc_map", "calc_trop_abs_delta",
                     "calc_trop_rel_delta", "calc_heart_total", "calc_ed_los_hr"}
    all_fields = dd.build_fields()
    assert dd.unresolved_branching_refs(all_fields) == []
    assert sum(1 for f in all_fields if f["source"] == "added") == 11  # sveat_trop_ngml removed in v2 Part 3
    assert [f["name"] for f in all_fields if f["identifier"]] == ["uhid_mrn"]
    for f in all_fields:
        if f["branching"]:
            dd.parse_expr(f["branching"])


def test_choice_codes_preserved():
    f = {x["name"]: x for x in dd.parse_csv()}
    assert {"code": "99", "label": "Unknown"} in f["rf_htn"]["choices"]
    assert f["prehosp_meds"]["choices"][-1] == {"code": "0", "label": "None"}


def test_calc_fields():
    fields = dd.build_fields()
    vals = {"elig_adult_cp": "1", "ts_door_triage": "2026-01-01T10:00", "ts_first_ecg": "2026-01-01T10:08",
            "ts_ed_disp": "2026-01-01T14:30", "height_cm": 170, "weight_kg": 70, "sbp_right": 120, "dbp_right": 80,
            "trop_0h_val": 10, "trop_1_2h_val": 15, "heart_history": "2", "heart_ecg": "1", "heart_age": "2",
            "heart_rf": "1", "heart_trop": "0"}
    out, _ = dd.apply_logic(vals, fields)
    assert out["calc_door_to_ecg"] == 8
    assert out["calc_ed_los_hr"] == 4.5
    assert out["calc_bmi"] == 24.2
    assert out["calc_map"] == 93
    assert out["calc_trop_abs_delta"] == 5
    assert out["calc_trop_rel_delta"] == 50
    assert out["calc_heart_total"] == 6
    assert out.get("calc_door_to_wire") is None


# 3. Branching
def test_branching_hides_and_clears():
    fields = dd.build_fields()
    vals = {"elig_adult_cp": "1", "rf_dm": "2", "rf_dm_dur": 5, "rf_dm_insulin": "1", "ecg0_ste_terr": ["1"], "ecg0_ste_max_mm": 2}
    out, vis = dd.apply_logic(vals, fields)
    assert {"rf_dm_dur", "rf_dm_insulin", "ecg0_ste_max_mm"} <= vis
    vals2 = {**out, "rf_dm": "0", "ecg0_ste_terr": ["0"]}
    out2, vis2 = dd.apply_logic(vals2, fields)
    assert "rf_dm_dur" not in vis2 and "rf_dm_insulin" not in vis2 and "ecg0_ste_max_mm" not in vis2
    assert out2["rf_dm_dur"] is None and out2["rf_dm_insulin"] is None and out2["ecg0_ste_max_mm"] is None


def test_cc_other_branching():
    fields = dd.build_fields()
    out, vis = dd.apply_logic({"elig_adult_cp": "1", "cc": ["8"], "cc_other_text": "Back pain"}, fields)
    assert "cc_other_text" in vis and "cc_8_dur_min" in vis
    out, vis = dd.apply_logic({**out, "cc": ["1"]}, fields)
    assert "cc_other_text" not in vis and out["cc_other_text"] is None


def test_part1_time_rules_and_structure():
    fields = [f for f in dd.build_fields() if f["form"] != dd.FOLLOWUP_FORM]
    order = []
    for f in fields:
        if f["form"] not in order:
            order.append(f["form"])
    assert order[:4] == ["admin_temporal", "demographics", "risk_factors_pmh", "symptom_phenotype"]
    names = {f["name"] for f in fields}
    assert "waist_cm" not in names and "chief_complaint" not in names and "occupation_activity" not in names
    base = {"elig_adult_cp": "1", "ts_symptom_onset": "2026-01-01T07:00", "ts_fmc": "2026-01-01T08:00", "ts_door_triage": "2026-01-01T08:42"}
    _, errs, _ = dd.validate_values({**base, "ts_door_triage": "2099-01-01T08:00"}, fields, "draft")
    assert any("future" in e["message"] for e in errs)
    for extra, field in (({"ts_fmc": "2026-01-01T09:00"}, "ts_door_triage"), ({"ts_first_ecg": "2026-01-01T08:30"}, "ts_first_ecg"),
                         ({"ts_trop_draw_0h": "2026-01-01T09:00", "ts_trop_res_0h": "2026-01-01T08:50"}, "ts_trop_res_0h"),
                         ({"ts_cath_activate": "2026-01-01T07:30"}, "ts_cath_activate")):
        _, errs, _ = dd.validate_values({**base, **extra}, fields, "draft")
        assert any(e["field"] == field for e in errs), (extra, errs)
    _, errs, _ = dd.validate_values({**base, "ts_first_ecg": "2026-01-01T08:30"}, fields, "draft")
    assert any(e["message"] == "First ECG Time cannot be before ED Triage Time (08:42)" or "(08:42)" in e["message"] for e in errs)
    _, errs, _ = dd.validate_values({**base, "ts_cath_activate": "2026-01-01T08:20"}, fields, "draft")
    assert any(e["field"] == "ts_cath_activate" for e in errs)
    _, errs, _ = dd.validate_values({**base, "prehosp_ecg": "1", "ts_cath_activate": "2026-01-01T08:20"}, fields, "draft")
    assert not any(e["field"] == "ts_cath_activate" for e in errs)
    vals, errs, _ = dd.validate_values({"elig_adult_cp": "1", "cc": ["1", "2"], "cc_1_dur_min": 120, "cc_2_dur_min": 1440, "cc_primary": "1",
                                        "pmh_prior_mi": "1", "pmh_prior_mi_date_unk": ["1"], "pmh_ckd": "2", "pmh_base_creat_na": ["1"]}, fields, "draft")
    assert not errs and vals.get("pmh_prior_mi_date") is None and vals.get("pmh_base_creat") is None
    _, errs, _ = dd.validate_values({"elig_adult_cp": "1", "cc": ["1"], "cc_primary": "2"}, fields, "draft")
    assert any(e["field"] == "cc_primary" for e in errs)
    data, _, _ = exporter.build_export(dd.build_fields(), [{**vals, "registry_id": "CPR-1"}], [], "csv", "coded", False, "x")
    rows = list(csv.reader(io.StringIO(zipfile.ZipFile(io.BytesIO(data)).read("records.csv").decode("utf-8-sig"))))
    row = dict(zip(rows[0], rows[1]))
    assert row["cc_1"] == "1" and row["cc_2"] == "1" and row["cc_3"] == "0" and row["cc_1_dur_min"] == "120" and row["cc_2_dur_min"] == "1440"
    assert row["cc_primary"] == "1" and "waist_cm" not in rows[0]


def test_ses_class():
    import dictionary_patch as dp
    bands = [{"points": p, "min_inr": m} for p, m in ((12, 200000), (10, 100000), (6, 75000), (4, 50000), (3, 30000), (2, 10000), (1, 0))]
    assert dp.ses_class({"education_level": "6", "occupation_type": "10", "family_income_monthly_inr": 120000}, bands) == "Upper (26)"
    assert dp.ses_class({"education_level": "6", "occupation_type": "10", "family_income_monthly_inr": 120000}, []) is None


def test_branching_operators():
    ctx = {"a": "1", "b": "", "c": ["2", "3"], "n": 5}
    assert dd.eval_branching("[a] = '1' and ([b] = '' or [n] > 10)", ctx)
    assert dd.eval_branching("[c(3)] = '1' and [c(1)] <> '1'", ctx)
    assert not dd.eval_branching("[n] > 5", ctx)
    assert not dd.eval_branching("[b] > 0", ctx)


def test_validation_min_max_and_required():
    fields = [f for f in dd.build_fields() if f["form"] != dd.FOLLOWUP_FORM]
    _, errs, _ = dd.validate_values({"elig_adult_cp": "1", "age_years": 15}, fields, "draft")
    assert errs and errs[0]["field"] == "age_years"
    _, errs, missing = dd.validate_values({"elig_adult_cp": "1", "age_years": 40}, fields, "complete")
    assert not errs and "bio_sex" in missing and "rf_dm_dur" not in missing
    _, errs, _ = dd.validate_values({"elig_adult_cp": "0"}, fields, "complete")
    assert any(e["field"] == "elig_adult_cp" for e in errs)


# 4. HEART
def _rf(n):
    keys = ["htn", "dm", "dyslip", "smoker", "fhx"]
    return {k: i < n for i, k in enumerate(keys)} | {"bmi": 25.0, "athero": False}


def test_heart_examples():
    r = sc.heart_score({"heart_history": 2, "heart_ecg": 2, "age": 68, **_rf(3), "trop_0h": 40, "trop_url": 10})
    assert r["complete"] and r["total"] == 10 and r["interpretation"]["level"] == "high"
    r = sc.heart_score({"heart_history": 0, "heart_ecg": 0, "age": 40, **_rf(0), "trop_0h": 5, "trop_url": 10})
    assert r["total"] == 0 and r["interpretation"]["level"] == "low"
    r = sc.heart_score({"heart_history": 0, "age": 40})
    assert not r["complete"] and "HEART ECG category" in r["missing"]


# 5. SVEAT
def test_sveat_examples():
    from datetime import datetime, timedelta
    enroll = datetime(2026, 6, 1, 10, 0)
    rec = {"enroll_datetime": enroll.strftime("%Y-%m-%dT%H:%M"), "pmh_prior_mi": "1",
           "pmh_prior_mi_date": (enroll - timedelta(days=60)).strftime("%Y-%m-%d"), "pmh_prior_pci": "0",
           "pmh_prior_cabg": "0", "pmh_periph_carotid_revasc": "0", "serial_ecgs": [{"secg_dynamic_change": "2"}], "age_years": 60,
           "trop_assay_type": "3", "trop_0h_val": 800, "trop_url_value": 40, "sveat_symptoms": "1"}
    inp, _ = sc.derive_inputs(rec)
    assert inp["sveat_hx"] == ["1"] and inp["sveat_ecg_cat"] == "1" and inp["sveat_trop_ratio"] == 20.0
    r = sc.sveat_score(inp)
    assert r["complete"] and r["total"] == 14
    low = {"age": 28, "sveat_symptoms": "3", "sveat_hx": [], "sveat_ecg_cat": "5", "sveat_trop_ratio": 0.5,
           "sveat_trop_normal_gt4h": True}
    assert sc.sveat_score(low)["total"] == -7
    c = sc.get_config()["sveat"]
    assert sc.sveat_age_points(75, c) == 1 and sc.sveat_age_points(76, c) == 2
    inp2, _ = sc.derive_inputs({**rec, "trop_url_value": None})
    r2 = sc.sveat_score(inp2)
    assert not r2["complete"] and r2["troponin_note"] and inp2["sveat_trop_ratio"] is None
    assert r["interpretation"]["label"].startswith("High risk")


# 6. EDACS
def test_edacs_examples():
    base = {"diaphoresis": False, "radiation": False, "pleuritic": False, "palpation": False, "known_cad": False}
    r = sc.edacs_score({**base, "age": 52, "sex": "1", **_rf(3), "diaphoresis": True, "radiation": True,
                        "new_ischemia": False, "trop_url": 20, "trop_0h": 5, "trop_1_2h": 6})
    assert r["total"] == 18 and r["interpretation"]["label"] == "Not low risk"
    r = sc.edacs_score({**base, "age": 40, "sex": "2", **_rf(3), "palpation": True,
                        "new_ischemia": False, "trop_url": 20, "trop_0h": 5})
    assert r["total"] == 0
    assert r["conditions"][1]["status"] == "not_evaluable"


# 7. TIMI
def test_timi_examples():
    r = sc.timi_ua_score({"age": 70, **_rf(3), "stenosis50": False, "aspirin_home": True, "angina2": True,
                          "st_dev05": True, "trop_pos": True})
    assert r["complete"] and r["total"] == 6
    r = sc.timi_stemi_score({"age": 78, "dm_htn_angina": True, "sbp": 90, "hr": 110, "killip": "1", "weight": 60,
                             "ant_ste_lbbb": True, "delay4h": True})
    assert r["total"] == 12
    inp, _ = sc.derive_inputs({"dx_acs_subtype": "1"})
    assert inp["timi_version"] == "stemi"


# 8. GRACE
def test_grace_example():
    r = sc.grace_score({"age": 72, "hr": 95, "sbp": 110, "creat": 1.0, "killip": "2", "arrest": False,
                        "st_dev": True, "enzymes": True})
    assert r["total"] == 202 and r["mortality"]["pct"] == 19.0
    assert sc.grace_score({"age": 72, "hr": 95, "sbp": 100, "creat": 1.0, "killip": "2", "arrest": False,
                           "st_dev": True, "enzymes": True})["breakdown"][2]["points"] == 43
    assert not sc.grace_score({"age": 72})["complete"]


# 9. Export (unit)
def test_export_csv_structure():
    fields = dd.build_fields()
    recs = [{"registry_id": "CPR-2026-00001", "uhid_mrn": "UH123", "cp_radiation": ["1", "4"], "bio_sex": "1",
             "record_status": "draft"},
            {"registry_id": "CPR-2026-00002", "uhid_mrn": "UH456", "cp_radiation": [], "record_status": "complete"}]
    fus = [{"registry_id": "CPR-2026-00001", "fu_timepoint": "1"}]
    data, name, _ = exporter.build_export(fields, recs, fus, "csv", "coded", False, "x")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert set(z.namelist()) == {"records.csv", "followups.csv", "serial_ecgs.csv", "data_dictionary.csv"}
    rows = list(csv.reader(io.StringIO(z.read("records.csv").decode("utf-8-sig"))))
    header = rows[0]
    assert len(rows) == 3 and "uhid_mrn" not in header
    assert "cp_radiation___1" in header and "cp_radiation" not in header
    assert rows[1][header.index("cp_radiation___4")] == "1" and rows[2][header.index("cp_radiation___4")] == "0"
    assert "fu_timepoint" not in header
    data, _, _ = exporter.build_export(fields, recs, fus, "csv", "labelled", True, "x")
    rows = list(csv.reader(io.StringIO(zipfile.ZipFile(io.BytesIO(data)).read("records.csv").decode("utf-8-sig"))))
    assert "uhid_mrn" in rows[0] and rows[1][rows[0].index("bio_sex")] == "Male"


# ---------- API tests (2, 9, 10, 11) ----------
@pytest.fixture(scope="module")
def tokens():
    from pymongo import MongoClient
    from dotenv import dotenv_values
    import bcrypt
    env = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
    db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]
    pw = "TEST_Passw0rd!x"
    made = {}
    for role in ("user", "faculty"):
        email = f"test_{role}_{uuid.uuid4().hex[:6]}@example.com"
        db.users.insert_one({"id": uuid.uuid4().hex, "email": email, "name": f"TEST_{role}", "role": role,
                             "password_hash": bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode(), "active": True,
                             "must_change_password": False, "created_at": "2026-01-01T00:00:00", "created_by": "test"})
        r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw, "role": role}, timeout=20)
        assert r.status_code == 200, r.text
        made[role] = {"email": email, "h": {"Authorization": f"Bearer {r.json()['token']}"}}
    yield made
    emails = [m["email"] for m in made.values()]
    db.users.delete_many({"email": {"$in": emails + ["test_created@example.com"]}})
    db.login_attempts.delete_many({"email": {"$in": emails}})
    db.audit_log.delete_many({"user_email": {"$in": emails}})


def test_role_tab_mismatch(tokens):
    r = requests.post(f"{API}/auth/login", json={"email": tokens["user"]["email"], "password": "TEST_Passw0rd!x", "role": "faculty"}, timeout=20)
    assert r.status_code == 401


def test_role_enforcement(tokens):
    u, f = tokens["user"]["h"], tokens["faculty"]["h"]
    exp = {"format": "csv", "mode": "coded"}
    assert requests.post(f"{API}/export", json=exp, headers=u, timeout=30).status_code == 403
    assert requests.post(f"{API}/records/delete", json={"ids": ["x"], "confirm": "DELETE"}, headers=u, timeout=20).status_code == 403
    assert requests.get(f"{API}/users", headers=u, timeout=20).status_code == 403
    assert requests.get(f"{API}/audit", headers=u, timeout=20).status_code == 403
    assert requests.post(f"{API}/users", json={"email": "test_created@example.com", "name": "x", "role": "user", "password": "abcdefghijk"}, headers=u, timeout=20).status_code == 403
    assert requests.post(f"{API}/export", json=exp, headers=f, timeout=30).status_code == 200
    assert requests.get(f"{API}/users", headers=f, timeout=20).status_code == 200
    assert requests.get(f"{API}/audit", headers=f, timeout=20).status_code == 200


def test_draft_roundtrip_export_delete(tokens):
    u, f = tokens["user"]["h"], tokens["faculty"]["h"]
    rec = requests.post(f"{API}/records", headers=u, timeout=20).json()
    assert rec["registry_id"].startswith("CPR-") and rec["enroll_datetime"]
    vals = {"elig_adult_cp": "1", "uhid_mrn": "TEST_UH999", "age_years": "55", "bio_sex": "1", "rf_dm": "0",
            "cp_radiation": ["1", "4"], "ecg0_ste_terr": ["0"], "height_cm": "170", "weight_kg": "70"}
    r = requests.put(f"{API}/records/{rec['id']}", json={"values": vals, "status": "draft", "version": rec["version"]}, headers=u, timeout=20)
    assert r.status_code == 200, r.text
    saved = r.json()
    # optimistic lock: stale version is rejected
    r2 = requests.put(f"{API}/records/{rec['id']}", json={"values": {"age_years": 56}, "status": "draft", "version": rec["version"]}, headers=u, timeout=20)
    assert r2.status_code == 409
    # complete blocked with missing list
    r3 = requests.put(f"{API}/records/{rec['id']}", json={"values": {}, "status": "complete", "version": saved["version"]}, headers=u, timeout=20)
    assert r3.status_code == 422 and "mode_arrival" in r3.json()["detail"]["missing_required"]
    got = requests.get(f"{API}/records/{rec['id']}", headers=u, timeout=20).json()
    assert got["age_years"] == 55 and got["cp_radiation"] == ["1", "4"] and got["rf_dm"] == "0"
    assert got["rf_dm_dur"] is None and got["calc_bmi"] == 24.2 and got["record_status"] == "draft"
    lst = requests.get(f"{API}/records", params={"q": rec["registry_id"]}, headers=u, timeout=20).json()
    assert lst["items"][0]["uhid_mrn"].endswith("999") and "TEST_UH" not in lst["items"][0]["uhid_mrn"]
    fu = requests.post(f"{API}/records/{rec['id']}/followups", json={"values": {"fu_timepoint": "1", "fu_date": "2026-02-01", "fu_status": "2"}}, headers=u, timeout=20)
    assert fu.status_code == 200, fu.text
    # export
    ex = requests.post(f"{API}/export", json={"format": "csv", "mode": "coded", "include_identifiers": False,
                                              "filtered": True, "filters": {"q": rec["registry_id"]}}, headers=f, timeout=30)
    z = zipfile.ZipFile(io.BytesIO(ex.content))
    rows = list(csv.reader(io.StringIO(z.read("records.csv").decode("utf-8-sig"))))
    assert len(rows) == 2 and "uhid_mrn" not in rows[0] and "cp_radiation___4" in rows[0]
    assert b"TEST_UH999" not in z.read("records.csv")
    # delete
    assert requests.post(f"{API}/records/delete", json={"ids": [rec["id"]], "confirm": "delete"}, headers=f, timeout=20).status_code == 400
    d = requests.post(f"{API}/records/delete", json={"ids": [rec["id"]], "confirm": "DELETE"}, headers=f, timeout=20)
    assert d.status_code == 200 and d.json() == {"deleted": 1, "followups_deleted": 1}
    assert requests.get(f"{API}/records/{rec['id']}", headers=f, timeout=20).status_code == 404
    aud = requests.get(f"{API}/audit", params={"action": "records_deleted"}, headers=f, timeout=20).json()["items"][0]
    assert aud["details"]["registry_ids"] == [rec["registry_id"]] and aud["details"]["count"] == 1
    assert "TEST_UH999" not in str(aud)
