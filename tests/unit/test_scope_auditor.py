from src.application.agents.scope_auditor import audit_code_against_tdd


def test_dual_repo_scope_audit_passes_when_channel_and_mock_match_tdd(tmp_path):
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "docs" / "TECHNICAL_DESIGN.md").write_text(
        """# Technical Design Document
## Section 3: API Contracts
- `POST /api/v1/orders`
- `GET /api/v1/orders/{orderId}`
- `GET /api/v1/vendor/inventory/{sku}`
""",
        encoding="utf-8",
    )

    (tmp_path / "channel-app" / "Controllers").mkdir(parents=True)
    (tmp_path / "channel-app" / "Controllers" / "OrdersController.cs").write_text(
        """
[ApiController]
[Route("api/v1/orders")]
public class OrdersController : ControllerBase {
    [HttpPost]
    public IActionResult Create() => Ok();
    [HttpGet("{id:guid}")]
    public IActionResult GetById(Guid id) => Ok();
}
""",
        encoding="utf-8",
    )

    (tmp_path / "mock-vendor-api").mkdir(parents=True)
    (tmp_path / "mock-vendor-api" / "main.py").write_text(
        """
from fastapi import FastAPI
app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/v1/vendor/inventory/{sku}")
def verify_inventory(sku: str):
    return {"sku": sku, "in_stock": True}
""",
        encoding="utf-8",
    )

    result = audit_code_against_tdd(tmp_path)
    assert result["status"] == "PASSED"
    assert result["score"] == 100
    assert result["repos_audited"] == ["channel-app", "mock-vendor-api"]
    assert result["missing_routes"] == []
    assert result["extra_routes"] == []


def test_scope_audit_detects_missing_and_out_of_scope_routes(tmp_path):
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "docs" / "TECHNICAL_DESIGN.md").write_text(
        "- `GET /api/v1/items`\n- `POST /api/v1/items`\n",
        encoding="utf-8",
    )

    (tmp_path / "channel-app").mkdir(parents=True)
    (tmp_path / "channel-app" / "main.py").write_text(
        """
from fastapi import FastAPI
app = FastAPI()

@app.get("/api/v1/items")
def list_items():
    return []

@app.delete("/api/v1/admin/nuke")
def secret_admin():
    return {}
""",
        encoding="utf-8",
    )

    result = audit_code_against_tdd(tmp_path)
    assert result["status"] == "DRIFT_DETECTED"
    assert "POST /api/v1/items" in result["missing_routes"]
    assert "DELETE /api/v1/admin/nuke" in result["extra_routes"]
    assert result["score"] < 100


def test_scope_auditor_normalizes_sample_ids_in_tdd_examples():
    from src.application.agents.scope_auditor import normalize_route

    assert normalize_route("/api/v1/accounts/acc-0001-usd") == "/api/v1/accounts/{param}"
    assert normalize_route("/api/v1/transfers/receipt/TXN-20231024-893A4B") == "/api/v1/transfers/receipt/{param}"
    assert normalize_route("/api/v2/transfers/name-inquiry") == "/api/v2/transfers/name-inquiry"
