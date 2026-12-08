# Helper (not a pytest): creates one TEST_ record for Part 3 UI checks; prints id and registry_id
import json
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
IST = ZoneInfo("Asia/Kolkata")


def ist(m):
    return (datetime.now(IST) - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M")


if __name__ == "__main__":
    h = {"Authorization": "Bearer " + requests.post(f"{API}/auth/login", json={"email": "test_user@example.com", "password": "TestPass#2026", "role": "user"}).json()["token"]}
    rec = requests.post(f"{API}/records", headers=h).json()
    vals = {"elig_adult_cp": "1", "patient_name": "TEST_part3_ui", "age_years": "60", "bio_sex": "1", "hr_bpm": "110", "pmh_vte": "1",
            "ts_symptom_onset": ist(600), "ts_door_triage": ist(400), "ts_first_ecg": ist(395),
            "trop_assay_type": "1", "trop_0h_val": "10", "trop_3_6h_val": "40", "trop_3_6h_time": ist(200),
            "serial_ecgs": [{"secg_time": ist(380), "secg_reason": "1"}, {"secg_time": ist(300), "secg_reason": "3"}]}
    if len(sys.argv) > 1 and sys.argv[1] == "full":
        vals.update({"fibrinolysis_given": "1"})
    r = requests.put(f"{API}/records/{rec['id']}", json={"values": vals, "status": "draft", "version": rec["version"]}, headers=h)
    assert r.status_code == 200, r.text
    r = requests.put(f"{API}/records/{rec['id']}", json={"values": {}, "status": "draft", "version": r.json()["version"]}, headers=h)
    d = r.json()
    print(json.dumps({"id": d["id"], "registry_id": d["registry_id"], "ratio": d.get("sveat_trop_ratio")}))
