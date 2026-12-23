import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.application.validation.contract_validator import (
    extract_vendor_openapi_from_tdd,
    run_pre_qa_contract_validation,
    validate_channel_client_against_openapi,
    validate_mock_repo_against_openapi,
    validate_response_payload_against_openapi,
)
from src.infrastructure.db.models import (
    Base,
    DefectORM,
    ProjectORM,
    WorkflowEventORM,
    WorkflowRunORM,
)

SAMPLE_TDD = """
# Technical Design Document

## Channel API Endpoints
- GET /api/v1/health

## Mock Vendor API Contracts
| Method | Endpoint | Description |
| --- | --- | --- |
| GET | /vendor/accounts/{accountId} | Fetch account balance |
| POST | /vendor/transfers | Execute vendor transfer |

```json
{
  "transfer_id": "tx-123",
  "status": "SETTLED",
  "amount": 250
}
```
"""


def test_extract_vendor_openapi_from_tdd_generates_valid_openapi_3_spec():
    spec = extract_vendor_openapi_from_tdd(SAMPLE_TDD)
    assert spec["openapi"] == "3.0.3"
    assert "/vendor/accounts/{accountId}" in spec["paths"]
    assert "get" in spec["paths"]["/vendor/accounts/{accountId}"]
    assert "/vendor/transfers" in spec["paths"]
    assert "post" in spec["paths"]["/vendor/transfers"]
    # Channel-only route must NOT pollute vendor OpenAPI spec
    assert "/api/v1/health" not in spec["paths"]

    # JSON response schema inferred for /vendor/transfers
    schema = spec["paths"]["/vendor/transfers"]["post"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert set(schema["required"]) == {"transfer_id", "status", "amount"}
    assert schema["properties"]["amount"]["type"] == "integer"


def test_validate_mock_and_channel_against_openapi_detects_mismatches_and_passes_valid(tmp_path: Path):
    spec = extract_vendor_openapi_from_tdd(SAMPLE_TDD)

    mock_dir = tmp_path / "mock-vendor-api"
    mock_dir.mkdir()
    # Missing POST /vendor/transfers initially
    (mock_dir / "main.py").write_text(
        'from fastapi import FastAPI\napp = FastAPI()\n@app.get("/vendor/accounts/{id}")\ndef get_acc(id: str):\n    return {"id": id}\n',
        encoding="utf-8",
    )

    mock_viols, mock_cnt = validate_mock_repo_against_openapi(mock_dir, spec)
    assert mock_cnt == 1
    assert len(mock_viols) == 1
    assert mock_viols[0].method == "POST"
    assert mock_viols[0].path == "/vendor/transfers"

    # Add missing route -> 0 mock violations
    (mock_dir / "main.py").write_text(
        'from fastapi import FastAPI\napp = FastAPI()\n'
        '@app.get("/vendor/accounts/{id}")\ndef get_acc(id: str):\n    return {"id": id}\n'
        '@app.post("/vendor/transfers")\ndef create_tx():\n    return {"transfer_id": "1", "status": "OK", "amount": 10}\n',
        encoding="utf-8",
    )
    mock_viols_ok, _ = validate_mock_repo_against_openapi(mock_dir, spec)
    assert mock_viols_ok == []

    # Channel app calls an undefined vendor endpoint -> flagged for Agent 3
    channel_dir = tmp_path / "channel-app"
    channel_dir.mkdir()
    (channel_dir / "vendor_client.py").write_text(
        'import httpx\nVENDOR_API_URL = "http://mock-vendor-api:8001"\n'
        'def call_vendor(acc_id):\n'
        '    httpx.get(f"{VENDOR_API_URL}/vendor/accounts/{acc_id}")\n'
        '    httpx.delete(f"{VENDOR_API_URL}/vendor/transfers")\n',
        encoding="utf-8",
    )
    client_viols, call_cnt = validate_channel_client_against_openapi(channel_dir, spec)
    assert call_cnt == 2
    assert len(client_viols) == 1
    assert client_viols[0].method == "DELETE"
    assert client_viols[0].path == "/vendor/transfers"


def test_validate_response_payload_against_openapi_schema():
    spec = extract_vendor_openapi_from_tdd(SAMPLE_TDD)

    ok = validate_response_payload_against_openapi(
        spec,
        method="POST",
        path="/vendor/transfers",
        status_code=200,
        payload={"transfer_id": "tx-1", "status": "SETTLED", "amount": 100},
    )
    assert ok == []

    bad = validate_response_payload_against_openapi(
        spec,
        method="POST",
        path="/vendor/transfers",
        status_code=200,
        payload={"transfer_id": "tx-1", "amount": "not-an-int"},
    )
    assert len(bad) == 2
    assert any("missing required field 'status'" in v.message for v in bad)
    assert any("expected type 'integer'" in v.message for v in bad)


def test_run_pre_qa_contract_validation_persists_defects_and_workflow_event(tmp_path: Path):
    ws = tmp_path / "ws"
    (ws / "docs").mkdir(parents=True)
    spec = extract_vendor_openapi_from_tdd(SAMPLE_TDD)
    (ws / "docs" / "VENDOR_OPENAPI.json").write_text(json.dumps(spec), encoding="utf-8")

    mock_dir = tmp_path / "mock-vendor-api"
    mock_dir.mkdir()
    (mock_dir / "main.py").write_text("# empty mock\n", encoding="utf-8")
    channel_dir = tmp_path / "channel-app"
    channel_dir.mkdir()

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        proj = ProjectORM(name="ContractProj", target_framework="python")
        db.add(proj)
        db.flush()
        run = WorkflowRunORM(project_id=proj.id, status="RUNNING", current_phase="DEVELOPMENT")
        db.add(run)
        db.commit()

        report = run_pre_qa_contract_validation(
            workspace_path=ws,
            mock_repo_path=mock_dir,
            channel_repo_path=channel_dir,
            db=db,
            project_id=proj.id,
            workflow_run_id=run.id,
        )
        assert report.passed is False
        assert len(report.violations) == 2

        defects = db.query(DefectORM).filter_by(project_id=proj.id, status="OPEN").all()
        assert len(defects) == 2
        ev = db.query(WorkflowEventORM).filter_by(workflow_run_id=run.id, event_type="CONTRACT_VALIDATION_FAILED").first()
        assert ev is not None
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
