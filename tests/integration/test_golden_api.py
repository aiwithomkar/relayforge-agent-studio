from __future__ import annotations

import io
import time
import zipfile
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app


def test_fixture_golden_run_to_verified_bundle():
    with TestClient(app) as client:
        assert client.get("/api/health").json()["provider_calls"]==0
        session=client.post("/api/session")
        assert session.status_code==201
        response=client.post("/api/runs",headers={"Idempotency-Key":uuid4().hex},json={"schemaVersion":1,"workflow_key":"thumbgen-v1","input_mode":"golden_preset","preset_id":"preset_quick_commerce_001","agent_runtime":"fixture","manual_brief":None,"reference_ids":[],"style_analyzer_provider":"auto","image_provider":"auto","thumbnail_text_mode":"integrated_model_text"})
        assert response.status_code==202,response.text
        run_id=response.json()["run_id"]
        deadline=time.time()+15
        while time.time()<deadline:
            snapshot=client.get(f"/api/runs/{run_id}").json()
            if snapshot["status"] in {"COMPLETED","FAILED"}: break
            time.sleep(.05)
        assert snapshot["status"]=="COMPLETED",snapshot
        assert len(snapshot["agents"])==len({a["path"] for a in snapshot["agents"]})==9
        assert [r["role"] for r in snapshot["references"]]==["identity",*["style"]*6,"topic"]
        page=client.get(f"/api/runs/{run_id}/events?after=0").json()
        seq=[e["seq"] for e in page["events"]]
        assert seq==list(range(1,len(seq)+1))
        final=next(a for a in snapshot["artifacts"] if a["logical_name"]=="thumbnail_final.png")
        image=Image.open(io.BytesIO(client.get(final["content_url"]).content))
        assert image.size==(1280,720)
        bundle=client.get(snapshot["bundle"]["url"])
        assert bundle.status_code==200 and bundle.headers["content-type"].startswith("application/zip")
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
            assert "bundle_manifest.json" in archive.namelist()

