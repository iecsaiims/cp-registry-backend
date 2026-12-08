# Part 3 change request: SVEAT ratio, Wells, ADD-RS, ED management calcs, culprit/TIMI table, 5th UDMI, follow-up 7-Day, settings
import io
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests
from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scores  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
PW = "TestPass#2026"
IST = ZoneInfo("Asia/Kolkata")
BASE = {"elig_adult_cp": "1"}
TROP34 = [{"assay_type": "1", "assay_name": "", "unit": "ng/L", "url_male": 34, "url_female": 34, "url_overall": None, "effective_from": "2020-01-01"}]


def _login(email, role):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": PW, "role": role}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.text}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def ctx():
    fac = _login("test_faculty@example.com", "faculty")
    usr = _login("test_user@example.com", "user")
    orig = requests.get(f"{API}/settings", headers=fac, timeout=20).json()
    rows = [{k: r[k] for k in ("assay_type", "assay_name", "unit", "url_male", "url_female", "url_overall", "effective_from")} for r in orig["troponin_urls"]]
    assert requests.put(f"{API}/settings/troponin_urls", json={"rows": TROP34}, headers=fac, timeout=20).status_code == 200
    created = []
    yield {"fac": fac, "usr": usr, "created": created}
    requests.put(f"{API}/settings/troponin_urls", json={"rows": rows}, headers=fac, timeout=20)
    requests.put(f"{API}/settings/sveat_citation", json={"caption": orig["sveat_citation"]}, headers=fac, timeout=20)
    requests.put(f"{API}/settings/udmi_labels", json=orig["udmi_labels"] or {}, headers=fac, timeout=20)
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


def ist(m):
    return (datetime.now(IST) - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M")


def _export(ctx):
    r = requests.post(f"{API}/export", json={"format": "xlsx", "mode": "coded"}, headers=ctx["fac"], timeout=120)
    assert r.status_code == 200, r.text[:300]
    return load_workbook(io.BytesIO(r.content), read_only=True)


def _sheet(wb, name):
    rows = list(wb[name].iter_rows(values_only=True))
    return list(rows[0]), [dict(zip(rows[0], r)) for r in rows[1:]]


# Dictionary changes
def test_dictionary_part3(ctx):
    d = requests.get(f"{API}/dictionary", headers=ctx["usr"], timeout=20).json()
    by = {f["name"]: f for f in d["fields"]}
    for gone in ("sveat_trop_ngml", "dx_mi_udmi_type", "timi_pre", "timi_post"):
        assert gone not in by
    for n in ("sveat_trop_ratio", "wells_items", "addrs_conditions", "addrs_pain", "addrs_exam", "ts_lysis", "door_to_needle_min",
              "calc_onset_to_treatment_min", "reperfusion_criteria", "reperfusion_st_ecg", "timi_pre_2", "timi_post_4", "dx_mi_5udmi",
              "dx_mi_proc_date", "calc_mi_proc_days", "discharge_meds_other", "ed_p2y12_dose", "ed_anticoag_dose", "fibrinolysis_dose",
              "ed_aspirin_pre_place", "cag_intervention_other"):
        assert n in by, n
    assert by["time_to_treatment_gt4h"]["type"] == "calc" and by["door_to_needle_min"]["type"] == "calc"
    assert [c["code"] for c in by["fu_timepoint"]["choices"]][:2] == ["5", "1"]
    assert ("3", "No (already received aspirin outside / pre-hospital)") in [(c["code"], c["label"]) for c in by["ed_aspirin"]["choices"]]
    assert "5" in [c["code"] for c in by["ed_vasopressors"]["choices"]]
    assert [c["code"] for c in by["dx_mi_5udmi"]["choices"]] == ["1", "2", "3", "4", "5", "99"]


# SVEAT troponin ratio (acceptance)
@pytest.mark.parametrize("high,ratio,pts", [(40, 1.18, 1), (120, 3.53, 2), (600, 17.65, 5), (30, 0.88, 0)])
def test_sveat_ratio(ctx, high, ratio, pts):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_sveat", "bio_sex": "1", "trop_assay_type": "1", "trop_0h_val": "10", "trop_3_6h_val": str(high)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert float(d["trop_url_value"]) == 34
    if d["sveat_trop_ratio"] is None:  # known bug: ratio derived before URL snapshot is applied; second save fills it
        d = _put(ctx, d, {}).json()
    assert d["sveat_trop_ratio"] == ratio
    res = scores.sveat_score({"sveat_trop_ratio": d["sveat_trop_ratio"]})
    tro = [c for c in res["breakdown"] if "Troponin" in c["component"]][0]
    assert tro["points"] == pts


def test_sveat_no_url_incomplete(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_sveat_nourl", "bio_sex": "1", "trop_assay_type": "2", "trop_0h_val": "50"})
    assert r.status_code == 200
    assert r.json().get("sveat_trop_ratio") is None
    res = scores.sveat_score({"trop_0h": 50})
    assert "URL" in str(res.get("troponin_note")) and res["complete"] is False


# Wells and ADD-RS auto totals (acceptance)
def test_wells_addrs(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_wells", "wells_items": ["3", "5", "6"],
                        "addrs_pain": ["1"], "addrs_exam": ["1"], "addrs_conditions": ["0"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert float(d["wells_pe_score"]) == 4.0
    assert int(d["add_rs_score"]) == 2
    # scores endpoint accepts wells/addrs fields
    r2 = requests.post(f"{API}/records/{rec['id']}/scores", json={"values": {"wells_items": ["1"], "addrs_pain": []}, "version": d["version"]},
                       headers=ctx["usr"], timeout=20)
    assert r2.status_code == 200, r2.text
    assert float(r2.json()["wells_pe_score"]) == 3.0 and int(r2.json()["add_rs_score"]) == 1


# ED management calcs (acceptance)
def test_door_to_needle_and_gt4h(ctx):
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_ed", "ts_symptom_onset": ist(400), "ts_door_triage": ist(200), "fibrinolysis_given": "1",
            "ts_lysis": ist(175), "fibrinolysis_dose": "TEST 50 mg"}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    d = r.json()
    assert int(float(d["door_to_needle_min"])) == 25
    assert int(d["calc_onset_to_treatment_min"]) == 225 and d["time_to_treatment_gt4h"] == "0"
    # wire crossing 5h after onset -> gt4h yes (lysis absent)
    r2 = _put(ctx, d, {"fibrinolysis_given": "0", "ts_symptom_onset": ist(400), "ts_wire_cross": ist(100), "ts_cath_activate": ist(150)})
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert int(d2["calc_onset_to_treatment_min"]) == 300 and d2["time_to_treatment_gt4h"] == "1"


def test_lysis_before_triage_rejected(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_lysis", "ts_door_triage": ist(100), "fibrinolysis_given": "1", "ts_lysis": ist(120)})
    assert r.status_code == 422 and "ts_lysis" in str(r.json())
    r2 = _put(ctx, rec, {**BASE, "ts_door_triage": ist(100), "fibrinolysis_given": "1", "ts_lysis": ist(-60)})
    assert r2.status_code == 422


# Culprit multi-select + TIMI rows exported; 5th UDMI procedure-related; discharge Other
def test_culprit_timi_udmi_export(ctx):
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_cag", "ts_door_triage": ist(300), "cag_performed": "1", "cag_culprit": ["2", "4"],
            "timi_pre_2": "0", "timi_post_2": "3", "timi_pre_4": "1", "timi_post_4": "2", "timi_pre_3": "2",
            "dx_category": "1", "dx_mi_5udmi": "3", "dx_mi_proc_type": "1", "dx_mi_proc_date": (datetime.now(IST) - timedelta(days=10)).strftime("%Y-%m-%d"),
            "cag_intervention": "98", "cag_intervention_other": "TEST other strat"}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    d = requests.get(f"{API}/records/{rec['id']}", headers=ctx["usr"], timeout=20).json()
    assert d["cag_culprit"] == ["2", "4"] and d["timi_pre_2"] == "0" and d["timi_post_4"] == "2"
    assert d.get("timi_pre_3") in (None, ""), "TIMI for non-selected vessel should be cleared"
    assert d["dx_mi_5udmi"] == "3" and d["dx_mi_proc_date"] and d.get("calc_mi_proc_days") is not None
    wb = _export(ctx)
    hdr, rows = _sheet(wb, wb.sheetnames[0])
    for c in ("cag_culprit___2", "cag_culprit___4", "timi_pre_2", "timi_post_2", "timi_pre_4", "timi_post_4", "dx_mi_5udmi", "wells_items___3",
              "addrs_pain___1", "sveat_trop_ratio"):
        assert c in hdr, c
    for gone in ("dx_mi_udmi_type", "sveat_trop_ngml", "timi_pre", "timi_post"):
        assert gone not in hdr
    mine = [x for x in rows if x["registry_id"] == d["registry_id"]][0]
    assert str(mine["cag_culprit___2"]) == "1" and str(mine["cag_culprit___4"]) == "1" and str(mine["timi_post_2"]) == "3"
    dh, drows = _sheet(wb, "data_dictionary")
    names = {list(x.values())[0] for x in drows}
    assert "dx_mi_5udmi" in names and "wells_items" in names and "sveat_trop_ngml" not in names and "dx_mi_udmi_type" not in names


# Follow-up 7-Day + date rules
def test_followup_7day(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_fu", "ts_door_triage": ist(60 * 24 * 20), "ts_ed_disp": ist(60 * 24 * 19)})
    assert r.status_code == 200, r.text
    day = lambda n: (datetime.now(IST) - timedelta(days=n)).strftime("%Y-%m-%d")  # noqa: E731
    base = {"fu_status": "1", "fu_vital_status": "1"}
    bad = requests.post(f"{API}/records/{rec['id']}/followups", json={"values": {**base, "fu_timepoint": "5", "fu_date": day(25)}}, headers=ctx["usr"], timeout=20)
    assert bad.status_code == 422, bad.text
    fut = requests.post(f"{API}/records/{rec['id']}/followups", json={"values": {**base, "fu_timepoint": "5", "fu_date": day(-3)}}, headers=ctx["usr"], timeout=20)
    assert fut.status_code == 422
    r30 = requests.post(f"{API}/records/{rec['id']}/followups", json={"values": {**base, "fu_timepoint": "1", "fu_date": day(1)}}, headers=ctx["usr"], timeout=20)
    assert r30.status_code == 200, r30.text
    r7 = requests.post(f"{API}/records/{rec['id']}/followups", json={"values": {**base, "fu_timepoint": "5", "fu_date": day(12)}}, headers=ctx["usr"], timeout=20)
    assert r7.status_code == 200, r7.text
    assert r7.json()["fu_timepoint"] == "5"


# Settings: SVEAT citation + UDMI labels (faculty only)
def test_settings_citation_udmi(ctx):
    for path, body in (("sveat_citation", {"caption": "x"}), ("udmi_labels", {})):
        assert requests.put(f"{API}/settings/{path}", json=body, headers=ctx["usr"], timeout=20).status_code == 403
    r = requests.put(f"{API}/settings/sveat_citation", json={"caption": "TEST_cite 2026"}, headers=ctx["fac"], timeout=20)
    assert r.status_code == 200 and r.json()["sveat_citation"] == "TEST_cite 2026"
    r = requests.put(f"{API}/settings/udmi_labels", json={"dx_mi_5udmi": {"1": "TEST Type 1 MI"}}, headers=ctx["fac"], timeout=20)
    assert r.status_code == 200 and r.json()["udmi_labels"]["dx_mi_5udmi"]["1"] == "TEST Type 1 MI"
    d = requests.get(f"{API}/dictionary", headers=ctx["usr"], timeout=20).json()
    lab = [c["label"] for f in d["fields"] if f["name"] == "dx_mi_5udmi" for c in f["choices"] if c["code"] == "1"]
    print("dictionary label after udmi edit:", lab)
    assert requests.put(f"{API}/settings/udmi_labels", json={"dx_mi_5udmi": {"77": "x"}}, headers=ctx["fac"], timeout=20).status_code == 422
    assert requests.put(f"{API}/settings/udmi_labels", json={"ed_aspirin": {"1": "x"}}, headers=ctx["fac"], timeout=20).status_code == 422
    v = requests.get(f"{API}/scoring-config", headers=ctx["usr"], timeout=20).json()
    assert "version" in v and v["config"]["sveat"]["trop_ratio_multipliers"]["high_min"] == 17.5


# Bug: first save that creates the URL snapshot must also store sveat_trop_ratio
def test_sveat_ratio_first_save(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_sveat1", "bio_sex": "1", "trop_assay_type": "1", "trop_0h_val": "40"})
    assert r.status_code == 200
    assert r.json()["sveat_trop_ratio"] == 1.18, "ratio not stored on the save that creates the trop_url snapshot"
