# Part 3 regression: a complete record with Part 3 fields downloads as PDF
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

API = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
IST = ZoneInfo("Asia/Kolkata")


def _h(email, role):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": "TestPass#2026", "role": role}, timeout=20)
    if r.status_code != 200:
        pytest.skip("login failed")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def ist(m):
    return (datetime.now(IST) - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M")


def _fill(f, i):
    if f["choices"]:
        code = f["choices"][0]["code"]
        return [code] if f["type"] == "checkbox" else code
    v = f.get("validation") or ""
    if v.startswith("datetime"):
        return ist(300 - i)
    if v.startswith("date"):
        return (datetime.now(IST) - timedelta(days=1)).strftime("%Y-%m-%d")
    if v in ("integer", "number"):
        lo = f.get("min") or "1"
        return str(lo)
    return "TEST"


def test_complete_record_pdf():
    usr, fac = _h("test_user@example.com", "user"), _h("test_faculty@example.com", "faculty")
    by = {f["name"]: f for f in requests.get(f"{API}/dictionary", headers=usr, timeout=20).json()["fields"]}
    rec = requests.post(f"{API}/records", headers=usr, timeout=20).json()
    try:
        vals = {"elig_adult_cp": "1", "patient_name": "TEST_pdf_part3", "age_years": "60", "bio_sex": "1", "ts_symptom_onset": ist(600),
                "ts_fmc": ist(420), "ts_door_triage": ist(400), "ts_first_ecg": ist(395), "ts_physician_assess": ist(390), "ts_trop_draw_0h": ist(385),
                "ts_trop_res_0h": ist(330), "ts_ed_disp": ist(100), "fibrinolysis_given": "1", "ts_lysis": ist(375), "cag_performed": "1",
                "cag_culprit": ["2", "4"], "timi_pre_2": "0", "timi_post_2": "3", "timi_pre_4": "1", "timi_post_4": "3", "dx_category": "1",
                "dx_mi_5udmi": "3", "dx_mi_proc_type": "1", "dx_mi_proc_date": (datetime.now(IST) - timedelta(days=5)).strftime("%Y-%m-%d"),
                "wells_items": ["3"], "addrs_pain": ["1"], "trop_not_done": ["1"]}
        r = None
        for i in range(8):
            r = requests.put(f"{API}/records/{rec['id']}", json={"values": vals, "status": "complete", "version": rec["version"]}, headers=usr, timeout=30)
            if r.status_code == 200:
                break
            det = r.json().get("detail", {})
            miss = det.get("missing_required", []) if isinstance(det, dict) else []
            errs = det.get("errors", []) if isinstance(det, dict) else []
            if not miss:
                pytest.fail(f"cannot complete: {errs}")
            for j, m in enumerate(miss):
                n = m["field"] if isinstance(m, dict) else m
                if n in by:
                    vals[n] = _fill(by[n], j)
        assert r.status_code == 200, r.text[:500]
        pdf = requests.get(f"{API}/records/{rec['id']}/pdf", headers=usr, timeout=60)
        assert pdf.status_code == 200, pdf.text[:300]
        assert pdf.content[:4] == b"%PDF" and len(pdf.content) > 3000
    finally:
        requests.post(f"{API}/records/delete", json={"ids": [rec["id"]], "confirm": "DELETE"}, headers=fac, timeout=20)
