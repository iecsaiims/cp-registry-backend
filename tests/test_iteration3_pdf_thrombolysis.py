"""Iteration 3: patient PDF download, thrombolysis chart uploads (category), POCUS mechanical complication field."""
import io
import os
from pathlib import Path

import pymupdf as fitz
import pytest
import requests
from dotenv import dotenv_values
from PIL import Image

FE_ENV = dotenv_values(Path(__file__).resolve().parents[2] / "frontend" / ".env")
BASE = (os.environ.get("REACT_APP_BACKEND_URL") or FE_ENV["REACT_APP_BACKEND_URL"]).rstrip("/") + "/api"
PW = "TestPass#2026"


def _hdr(email, role):
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": PW, "role": role}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def hu():
    return _hdr("test_user@example.com", "user")


@pytest.fixture(scope="module")
def hf():
    return _hdr("test_faculty@example.com", "faculty")


@pytest.fixture(scope="module")
def created(hf):
    ids = []
    yield ids
    if ids:
        requests.post(f"{BASE}/records/delete", json={"ids": ids, "confirm": "DELETE"}, headers=hf, timeout=20)


@pytest.fixture(scope="module")
def dictionary(hu):
    return requests.get(f"{BASE}/dictionary", headers=hu, timeout=20).json()


@pytest.fixture(scope="module")
def template_values(hu, dictionary):
    """Patient values of the main agent's complete TEST record (CPR-2026-00004), used to build a complete copy."""
    r = requests.get(f"{BASE}/records", params={"q": "CPR-2026-00004"}, headers=hu, timeout=20).json()
    items = r.get("items", r) if isinstance(r, dict) else r
    match = [x for x in items if x.get("registry_id") == "CPR-2026-00004"]
    if not match:
        pytest.skip("template record CPR-2026-00004 missing")
    rec = requests.get(f"{BASE}/records/{match[0]['id']}", headers=hu, timeout=20).json()
    fields = dictionary["fields"]
    names = [f["name"] for f in fields if f["form"] != "follow_up" and f["type"] != "calc" and f["name"] != "registry_id"]
    vals = {n: rec.get(n) for n in names if n in rec}
    return rec, vals


def _png(color=(10, 120, 200)):
    b = io.BytesIO()
    Image.new("RGB", (300, 120), color).save(b, "PNG")
    return b.getvalue()


def _pdf_bytes():
    d = fitz.open()
    p = d.new_page()
    p.insert_text((72, 72), "TEST_CHART_PDF_PAGE")
    return d.tobytes()


def _put(rid, h, values, status="draft"):
    v = requests.get(f"{BASE}/records/{rid}", headers=h, timeout=20).json()["version"]
    return requests.put(f"{BASE}/records/{rid}", json={"values": values, "status": status, "version": v}, headers=h, timeout=20)


def _upload(rid, h, content, name, ctype, category):
    return requests.post(f"{BASE}/records/{rid}/ecg-files", files={"file": (name, content, ctype)},
                         data={"label": f"TEST_{category}", "category": category}, headers=h, timeout=30)


# --- dictionary: new POCUS field
def test_dictionary_has_pocus_mech(dictionary):
    f = next(x for x in dictionary["fields"] if x["name"] == "pocus_mech_complication")
    assert f["type"] == "text" and f["form"] == "biomarkers_diagnostics"


# --- POCUS branching: hidden + cleared when pocus_performed=0
def test_pocus_mech_branch(hu, created):
    rec = requests.post(f"{BASE}/records", json={"patient_name": "TEST_pocus"}, headers=hu, timeout=20).json()
    created.append(rec["id"])
    r = _put(rec["id"], hu, {"elig_adult_cp": "1", "pocus_performed": "1", "pocus_mech_complication": "TEST_VSR"})
    assert r.status_code == 200, r.text
    assert r.json()["pocus_mech_complication"] == "TEST_VSR"
    r = _put(rec["id"], hu, {"elig_adult_cp": "1", "pocus_performed": "0", "pocus_mech_complication": "TEST_VSR"})
    assert r.status_code == 200
    assert not r.json().get("pocus_mech_complication")


# --- Thrombolysis chart upload gated on saved fibrinolysis_given
def test_thrombolysis_chart_gating_and_category_lists(hu, created):
    rec = requests.post(f"{BASE}/records", json={"patient_name": "TEST_thrombo"}, headers=hu, timeout=20).json()
    created.append(rec["id"])
    rid = rec["id"]
    assert _put(rid, hu, {"elig_adult_cp": "1"}).status_code == 200
    r = _upload(rid, hu, _png(), "c.png", "image/png", "thrombolysis_chart")
    assert r.status_code == 409, r.text
    assert _put(rid, hu, {"elig_adult_cp": "1", "fibrinolysis_given": "0"}).status_code == 200
    assert _upload(rid, hu, _png(), "c.png", "image/png", "thrombolysis_chart").status_code == 409
    assert _put(rid, hu, {"elig_adult_cp": "1", "fibrinolysis_given": "1"}).status_code == 200
    r1 = _upload(rid, hu, _png(), "chart.png", "image/png", "thrombolysis_chart")
    assert r1.status_code == 200, r1.text
    assert r1.json()["category"] == "thrombolysis_chart"
    r2 = _upload(rid, hu, _pdf_bytes(), "chart.pdf", "application/pdf", "thrombolysis_chart")
    assert r2.status_code == 200, r2.text
    e = _upload(rid, hu, _png((200, 0, 0)), "ecg.png", "image/png", "ecg")
    assert e.status_code == 200 and e.json()["category"] == "ecg"
    ecg = requests.get(f"{BASE}/records/{rid}/ecg-files", params={"category": "ecg"}, headers=hu, timeout=20).json()
    th = requests.get(f"{BASE}/records/{rid}/ecg-files", params={"category": "thrombolysis_chart"}, headers=hu, timeout=20).json()
    default = requests.get(f"{BASE}/records/{rid}/ecg-files", headers=hu, timeout=20).json()
    assert [x["id"] for x in ecg] == [e.json()["id"]]
    assert [x["id"] for x in default] == [e.json()["id"]]
    assert {x["id"] for x in th} == {r1.json()["id"], r2.json()["id"]}
    bad = requests.get(f"{BASE}/records/{rid}/ecg-files", params={"category": "bogus"}, headers=hu, timeout=20)
    assert bad.status_code == 422
    bad_up = _upload(rid, hu, _png(), "c.png", "image/png", "bogus")
    assert bad_up.status_code == 422


# --- PDF 409 for draft
def test_pdf_draft_409(hu, hf, created):
    rec = requests.post(f"{BASE}/records", json={"patient_name": "TEST_draftpdf"}, headers=hu, timeout=20).json()
    created.append(rec["id"])
    for h in (hu, hf):
        r = requests.get(f"{BASE}/records/{rec['id']}/pdf", headers=h, timeout=30)
        assert r.status_code == 409
    assert requests.get(f"{BASE}/records/{rec['id']}/pdf", timeout=20).status_code in (401, 403)


# --- PDF on complete record (copy of template) with ECG + thrombolysis attachments, User and Faculty
def _fill(f):
    if f["type"] == "checkbox":
        return [f["choices"][0]["code"]]
    if f["choices"]:
        return f["choices"][0]["code"]
    if f["type"] == "yesno":
        return "0"
    if f["validation"] == "datetime_ymd":
        return "2026-01-10T10:00"
    if f["validation"] in ("integer", "number"):
        lo = float(f["min"]) if f["min"] not in (None, "") else 0
        return int(lo) + 1 if f["validation"] == "integer" else lo + 1
    return "TEST_value"


def test_pdf_complete_full(hu, hf, created, template_values, dictionary):
    _, vals = template_values
    vals = {**vals, "patient_name": "TEST_PDF Patient", "uhid_mrn": "TESTUH999", "fibrinolysis_given": "1"}
    rec = requests.post(f"{BASE}/records", json={"patient_name": "TEST_PDF Patient"}, headers=hu, timeout=20).json()
    created.append(rec["id"])
    rid = rec["id"]
    by = {f["name"]: f for f in dictionary["fields"]}
    for _ in range(8):
        r = _put(rid, hu, vals, "complete")
        if r.status_code != 422:
            break
        det = r.json()["detail"]
        for n in det.get("missing_required", []) + [e["field"] for e in det.get("errors", [])]:
            vals[n] = _fill(by[n])
    assert r.status_code == 200, r.text[:800]
    assert r.json()["record_status"] == "complete"
    assert _upload(rid, hu, _png(), "ecg.png", "image/png", "ecg").status_code == 200
    assert _upload(rid, hu, _png((0, 200, 0)), "chart.png", "image/png", "thrombolysis_chart").status_code == 200
    assert _upload(rid, hu, _pdf_bytes(), "chart.pdf", "application/pdf", "thrombolysis_chart").status_code == 200
    for h in (hu, hf):
        p = requests.get(f"{BASE}/records/{rid}/pdf", headers=h, timeout=60)
        assert p.status_code == 200, p.text[:300]
        assert p.headers["content-type"].startswith("application/pdf")
        assert rec["registry_id"] in p.headers.get("content-disposition", "")
        doc = fitz.open(stream=p.content, filetype="pdf")
        text = "\n".join(pg.get_text() for pg in doc)
        assert rec["registry_id"] in text
        assert "TEST_PDF Patient" in text and "TESTUH999" in text
        assert "Attachments" in text
        assert "ECG:" in text and "Thrombolysis monitoring chart:" in text
        assert "Fibrinolytic Therapy Administered?" in text
        img_count = sum(len(pg.get_images()) for pg in doc)
        assert img_count >= 3, img_count
    au = requests.get(f"{BASE}/audit", params={"action": "pdf_downloaded"}, headers=hf, timeout=20).json()
    items = au.get("items", au) if isinstance(au, dict) else au
    assert any((x.get("details") or x).get("registry_id") == rec["registry_id"] or x.get("registry_id") == rec["registry_id"] for x in items)
