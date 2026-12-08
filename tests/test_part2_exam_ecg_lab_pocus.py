# Part 2 change request: exam, cardiac arrest, serial ECGs, troponin URL table, labs, POCUS, settings, export
import io
import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests
from openpyxl import load_workbook

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
PW = "TestPass#2026"
IST = ZoneInfo("Asia/Kolkata")
BASE = {"elig_adult_cp": "1"}
RESTORE_TROP = [{"assay_type": "1", "assay_name": "", "unit": "ng/L", "url_male": 34, "url_female": 16, "url_overall": None,
                 "effective_from": "2020-01-01"}]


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
    created = []
    yield {"fac": fac, "usr": usr, "created": created, "orig": orig}
    requests.put(f"{API}/settings/troponin_urls", json={"rows": orig["troponin_urls"]}, headers=fac, timeout=20)
    requests.put(f"{API}/settings/lung_zones", json=orig["lung_zones"], headers=fac, timeout=20)
    requests.put(f"{API}/settings/lab_ranges", json=orig["lab_ranges"], headers=fac, timeout=20)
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


def _export(ctx):
    r = requests.post(f"{API}/export", json={"format": "xlsx", "mode": "coded"}, headers=ctx["fac"], timeout=120)
    assert r.status_code == 200, r.text[:300]
    return load_workbook(io.BytesIO(r.content), read_only=True)


def _sheet(wb, name):
    rows = list(wb[name].iter_rows(values_only=True))
    return list(rows[0]), [dict(zip(rows[0], r)) for r in rows[1:]]


# Dictionary: removed + new fields
def test_dictionary_fields(ctx):
    d = requests.get(f"{API}/dictionary", headers=ctx["usr"], timeout=20).json()
    names = {f["name"] for f in d["fields"]}
    for gone in ("trop_99th_url", "cardiac_arrest_rosc", "pocus_lung_blines", "ecg1_time", "ecg2_time", "ecg1_performed"):
        assert gone not in names
    for n in ("exam_general", "arrest_time", "arrest_ih_time", "calc_arrest_to_rosc_min", "ecg0_chamber", "ecg0_omi_patterns",
              "trop_url_value", "trop_not_done", "pocus_lus_bline_zones", "pocus_lus_pattern", "pocus_lus_findings", "exam_lung_5_zones"):
        assert n in names, n
    by = {f["name"]: f for f in d["fields"]}
    assert len(by["ecg0_omi_patterns"]["choices"]) == 12
    assert by["trop_0h_val"]["required"] is False
    assert [c["label"] for c in by["pocus_pericard_eff"]["choices"]][1] == "Small (<10 mm)"
    assert "secg_time" in [f["name"] for f in d["serial_ecg_fields"]]


# Settings permissions
def test_user_cannot_edit_settings(ctx):
    for path, body in (("lung_zones", {"Z1": "a", "Z2": "b", "Z3": "c", "Z4": "d"}), ("troponin_urls", {"rows": []}),
                       ("lab_ranges", {}), ("omi_caption", {"caption": "x"})):
        r = requests.put(f"{API}/settings/{path}", json=body, headers=ctx["usr"], timeout=20)
        assert r.status_code == 403, (path, r.status_code)
    assert requests.get(f"{API}/settings", headers=ctx["usr"], timeout=20).status_code == 200


def test_settings_validation(ctx):
    bad = {"rows": [{"assay_type": "1", "unit": "ng/L", "effective_from": "2020-01-01"}]}
    assert requests.put(f"{API}/settings/troponin_urls", json=bad, headers=ctx["fac"], timeout=20).status_code == 422
    assert requests.put(f"{API}/settings/lab_ranges", json={"lab_k": {"low": 6, "high": 3}}, headers=ctx["fac"], timeout=20).status_code == 422
    assert requests.put(f"{API}/settings/lab_ranges", json={"lab_xx": {"low": 1}}, headers=ctx["fac"], timeout=20).status_code == 422


# Acceptance 1: five serial ECGs ascending + export sheet
def test_serial_ecgs_five_and_export(ctx):
    rec = _new(ctx)
    first = ist(300)
    items = [{"secg_time": ist(250 - i * 30), "secg_reason": "1", "secg_rate": str(70 + i)} for i in range(5)]
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_serial5", "ts_first_ecg": first, "serial_ecgs": items})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert [e["ecg_no"] for e in saved["serial_ecgs"]] == [1, 2, 3, 4, 5]
    got = requests.get(f"{API}/records/{rec['id']}", headers=ctx["usr"], timeout=20).json()
    assert len(got["serial_ecgs"]) == 5
    # out of order
    bad = [dict(x) for x in items]
    bad[3]["secg_time"] = ist(260)
    r2 = _put(ctx, got, {**BASE, "serial_ecgs": bad})
    assert r2.status_code == 422
    msgs = [e["message"] for e in r2.json()["detail"]["errors"]]
    assert any("Serial ECG 4 time cannot be before" in m for m in msgs), msgs
    # before first ECG
    r3 = _put(ctx, got, {**BASE, "serial_ecgs": [{"secg_time": ist(400)}]})
    assert r3.status_code == 422 and "First ECG" in str(r3.json())
    # future
    r4 = _put(ctx, got, {**BASE, "serial_ecgs": [{"secg_time": ist(-120)}]})
    assert r4.status_code == 422, r4.text
    wb = _export(ctx)
    hdr, rows = _sheet(wb, "serial_ecgs")
    assert hdr[:2] == ["registry_id", "ecg_no"] and "secg_time" in hdr and "secg_chamber___1" in hdr
    mine = [x for x in rows if x["registry_id"] == got["registry_id"]]
    assert len(mine) == 5 and [x["ecg_no"] for x in mine] == [1, 2, 3, 4, 5]
    ctx["serial_rec"] = got


# Acceptance 3: only 3-6h troponin, delta n/a, assay required_if
def test_troponin_partial_and_required_if(ctx):
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_trop", "ts_door_triage": ist(300), "trop_3_6h_val": "40", "trop_3_6h_time": ist(60)}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d.get("calc_trop_abs_delta") in (None, "") and d.get("calc_trop_rel_delta") in (None, "")
    r2 = _put(ctx, d, vals, status="complete")
    assert r2.status_code == 422
    missing = r2.json()["detail"]["missing_required"]
    mnames = [m if isinstance(m, str) else m.get("field") for m in missing]
    assert "trop_assay_type" in str(mnames) and "trop_0h_val" not in str(mnames)
    rec2 = _new(ctx)
    r3 = _put(ctx, rec2, {**BASE}, status="complete")
    assert r3.status_code == 422
    m3 = str(r3.json()["detail"]["missing_required"])
    assert "trop_assay_type" not in m3 and "trop_0h_val" not in m3
    # two values -> deltas computed earliest to latest
    r4 = _put(ctx, d, {**vals, "trop_0h_val": "20", "ts_trop_draw_0h": ist(200), "trop_assay_type": "1"})
    assert r4.status_code == 200, r4.text
    assert float(r4.json()["calc_trop_abs_delta"]) == 20 and float(r4.json()["calc_trop_rel_delta"]) == 100


# Acceptance 4: URL snapshot
def test_trop_url_snapshot(ctx):
    r = requests.put(f"{API}/settings/troponin_urls", json={"rows": RESTORE_TROP}, headers=ctx["fac"], timeout=20)
    assert r.status_code == 200
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_snap", "bio_sex": "2", "trop_assay_type": "1", "ts_door_triage": ist(300)}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    assert float(r.json()["trop_url_value"]) == 16 and r.json()["trop_url_unit"] == "ng/L"
    rows = [{**RESTORE_TROP[0], "url_female": 20}]
    assert requests.put(f"{API}/settings/troponin_urls", json={"rows": rows}, headers=ctx["fac"], timeout=20).status_code == 200
    r2 = _put(ctx, r.json(), {**vals, "trop_0h_val": "5"})
    assert r2.status_code == 200 and float(r2.json()["trop_url_value"]) == 16
    got = requests.get(f"{API}/records/{rec['id']}", headers=ctx["usr"], timeout=20).json()
    assert float(got["trop_url_value"]) == 16
    # male gets 34; assay without row -> None
    r3 = _put(ctx, got, {**vals, "bio_sex": "1"})
    assert float(r3.json()["trop_url_value"]) == 34
    r4 = _put(ctx, r3.json(), {**vals, "bio_sex": "1", "trop_assay_type": "2"})
    assert r4.json().get("trop_url_value") is None
    requests.put(f"{API}/settings/troponin_urls", json={"rows": RESTORE_TROP}, headers=ctx["fac"], timeout=20)


# Acceptance 5: lung zones, side, export columns
def test_lung_zones_export(ctx):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "patient_name": "TEST_lung", "exam_lungs": ["5"], "exam_lung_5_zones": ["R3", "R4"],
                         "exam_general": ["1", "98"], "exam_general_other": "TEST_rash",
                         "pocus_performed": "1", "pocus_lus_bline_zones": ["R1", "R2", "L1", "L3"], "pocus_pericard_eff": "2",
                         "pocus_pericard_depth_mm": "14"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["exam_lung_5_side"] == "Right"
    assert d["pocus_lus_pattern"] == "Diffuse bilateral"
    wb = _export(ctx)
    hdr, rows = _sheet(wb, "records")
    row = next(x for x in rows if x["registry_id"] == d["registry_id"])
    assert row["exam_lung_5_zones___R3"] == 1 and row["exam_lung_5_zones___R4"] == 1
    assert all(row[f"exam_lung_5_zones___{z}"] == 0 for z in ("R1", "R2", "L1", "L2", "L3", "L4"))
    assert row["exam_lung_5_side"] == "Right" and row["exam_general___98"] == 1
    dh, drows = _sheet(wb, "data_dictionary")
    dnames = {x[dh[0]] for x in drows}
    for n in ("exam_general", "arrest_time", "ecg0_chamber", "ecg0_omi_patterns", "secg_time", "trop_url_value", "pocus_lus_pattern"):
        assert n in dnames, n
    for n in ("ecg1_time", "ecg2_time", "trop_99th_url", "cardiac_arrest_rosc", "pocus_lung_blines"):
        assert n not in dnames, n
    for n in ("ecg1_time", "trop_99th_url", "cardiac_arrest_rosc"):
        assert n not in hdr


@pytest.mark.parametrize("zones,expected", [(["R1"], "Focal"), (["R1", "R2", "R3", "L1"], "Asymmetric"), ([], "None"),
                                            (["L1", "L2"], "Focal"), (["R1", "R2", "R3"], "Asymmetric")])
def test_lus_pattern(ctx, zones, expected):
    rec = _new(ctx)
    r = _put(ctx, rec, {**BASE, "pocus_performed": "1", "pocus_lus_bline_zones": zones})
    assert r.status_code == 200, r.text
    assert r.json()["pocus_lus_pattern"] == expected


# Cardiac arrest at admission + in hospital
def test_arrest_times(ctx):
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_arrest", "ts_symptom_onset": ist(300), "cardiac_arrest_admission": "1",
            "arrest_time": ist(200), "arrest_rosc": "1", "arrest_rosc_time": ist(175), "arrest_gcs": "8"}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    assert int(float(r.json()["calc_arrest_to_rosc_min"])) == 25
    assert _put(ctx, r.json(), {**vals, "arrest_time": ist(320)}).status_code == 422
    assert _put(ctx, r.json(), {**vals, "arrest_rosc_time": ist(210)}).status_code == 422
    assert _put(ctx, r.json(), {**vals, "arrest_gcs": "2"}).status_code == 422
    assert _put(ctx, r.json(), {**vals, "arrest_rosc_time": ist(-60)}).status_code == 422


# In-hospital cardiac arrest (complication code 4)
def test_inhosp_arrest(ctx):
    rec = _new(ctx)
    vals = {**BASE, "patient_name": "TEST_ih", "ts_symptom_onset": ist(500), "ed_disposition": "2", "inhosp_complications": ["4"],
            "arrest_ih_time": ist(100), "arrest_ih_rosc": "1", "arrest_ih_rosc_time": ist(88)}
    r = _put(ctx, rec, vals)
    assert r.status_code == 200, r.text
    assert int(float(r.json()["calc_arrest_ih_to_rosc_min"])) == 12
    assert "cardiac_arrest_rosc" not in r.json()
    assert _put(ctx, r.json(), {**vals, "arrest_ih_rosc_time": ist(120)}).status_code == 422
    # branching off -> values cleared
    r2 = _put(ctx, r.json(), {**vals, "inhosp_complications": ["1"]})
    assert r2.status_code == 200 and r2.json().get("arrest_ih_time") in (None, "")


# Settings round trip: zones, lab ranges
def test_settings_roundtrip(ctx):
    z = {"Z1": "TEST_apex", "Z2": "Lower anterior", "Z3": "Lateral", "Z4": "Posterior-basal"}
    r = requests.put(f"{API}/settings/lung_zones", json=z, headers=ctx["fac"], timeout=20)
    assert r.status_code == 200 and r.json()["lung_zones"]["Z1"] == "TEST_apex"
    r = requests.put(f"{API}/settings/lab_ranges", json={"lab_k": {"low": 3.4, "high": 5.2}}, headers=ctx["fac"], timeout=20)
    assert r.status_code == 200 and r.json()["lab_ranges"]["lab_k"] == {"low": 3.4, "high": 5.2}
    assert r.json()["lab_ranges"]["lab_hb"]["low"] == ctx["orig"]["lab_ranges"]["lab_hb"]["low"]
    requests.put(f"{API}/settings/lung_zones", json=ctx["orig"]["lung_zones"], headers=ctx["fac"], timeout=20)
    requests.put(f"{API}/settings/lab_ranges", json=ctx["orig"]["lab_ranges"], headers=ctx["fac"], timeout=20)


def test_omi_guide_default(ctx):
    s = requests.get(f"{API}/settings", headers=ctx["usr"], timeout=20).json()
    g = s["omi_guide"]
    assert g["caption"] and (g["file_id"] or g["default_url"])
    if g["default_url"] and not g["file_id"]:
        url = g["default_url"]
        if url.startswith("/"):  # bundled with the frontend (frontend/public)
            assert (Path(__file__).resolve().parents[2] / "frontend" / "public" / url.lstrip("/")).is_file() or not (Path(__file__).resolve().parents[2] / "frontend").is_dir()
        else:
            assert requests.get(url, timeout=30).status_code == 200
