import json
import pytest

from src.application.guardrails.brownfield_guard import BrownfieldGuard, extract_codebase_dna
from src.application.guardrails.output_guardrail import OutputSafetyError


def test_blocks_destructive_ddl_unless_explicitly_approved(tmp_path):
    existing = ["src/models.py", "src/routes.py", "src/service.py", "src/main.py"]
    proposed = {"src/models.py": "conn.execute('DROP TABLE users')"}

    with pytest.raises(OutputSafetyError) as exc:
        BrownfieldGuard.enforce_brownfield_patch(tmp_path, proposed, existing, user_context="Add email column")
    assert exc.value.matched_rule == "DESTRUCTIVE_DROP_TABLE"

    # Explicitly authorized in user prompt/TDD -> allowed
    res = BrownfieldGuard.enforce_brownfield_patch(
        tmp_path, proposed, existing, user_context="Please drop table legacy_users"
    )
    assert res["allowed"] is True


def test_blocks_editing_existing_migration_but_allows_new_additive_migration(tmp_path):
    existing = ["alembic/versions/001_init.py", "src/models.py"]

    with pytest.raises(OutputSafetyError) as exc:
        BrownfieldGuard.enforce_brownfield_patch(
            tmp_path,
            {"alembic/versions/001_init.py": "def upgrade(): pass"},
            existing,
        )
    assert exc.value.matched_rule == "EXISTING_MIGRATION_MODIFIED"

    # New additive migration with downgrade() dropping column is allowed
    new_mig = (
        "def upgrade():\n"
        "    op.add_column('users', sa.Column('phone', sa.String(20)))\n"
        "def downgrade():\n"
        "    op.drop_column('users', 'phone')\n"
    )
    res = BrownfieldGuard.enforce_brownfield_patch(
        tmp_path,
        {"alembic/versions/002_add_phone.py": new_mig},
        existing,
    )
    assert res["allowed"] is True


def test_blocks_unrequested_new_dependency_and_allows_requested_one(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\nsqlalchemy==2.0.0\n", encoding="utf-8")
    existing = ["requirements.txt", "src/main.py"]

    with pytest.raises(OutputSafetyError) as exc:
        BrownfieldGuard.enforce_brownfield_patch(
            tmp_path,
            {"requirements.txt": "fastapi==0.115.0\nsqlalchemy==2.0.0\ncelery==5.4.0\n"},
            existing,
            user_context="Fix login validation bug",
        )
    assert exc.value.matched_rule == "UNREQUESTED_DEPENDENCY_ADDED"
    assert "celery" in str(exc.value)

    # Explicitly requested in TDD/prompt -> allowed
    res = BrownfieldGuard.enforce_brownfield_patch(
        tmp_path,
        {"requirements.txt": "fastapi==0.115.0\nsqlalchemy==2.0.0\nredis==5.0.0\n"},
        existing,
        user_context="Add redis caching layer",
    )
    assert res["allowed"] is True


def test_blast_radius_cap_blocks_oversized_patch_and_allows_surgical_patch(tmp_path):
    existing = ["src/a.py", "src/b.py", "src/c.py", "src/d.py", "src/e.py"]

    # Touching 1/5 (20%) -> allowed
    assert BrownfieldGuard.enforce_brownfield_patch(
        tmp_path, {"src/a.py": "x = 1"}, existing, max_patch_ratio=0.6
    )["allowed"] is True

    # Touching 4/5 (80% > 60% cap) -> blocked
    oversized = {f"src/{ch}.py": "rewritten = True" for ch in ("a", "b", "c", "d")}
    with pytest.raises(OutputSafetyError) as exc:
        BrownfieldGuard.enforce_brownfield_patch(
            tmp_path, oversized, existing, user_context="Add field to a.py", max_patch_ratio=0.6
        )
    assert exc.value.matched_rule == "BLAST_RADIUS_EXCEEDED"


def test_extract_codebase_dna_summarizes_existing_repo(tmp_path):
    paths = [
        "Controllers/OrdersController.cs",
        "Services/OrderService.cs",
        "Models/Order.cs",
        "Migrations/20260101_Initial.cs",
        "Tests/OrderTests.cs",
    ]
    dna = extract_codebase_dna(tmp_path, paths)
    assert "Controllers" in dna and "Services" in dna
    assert "PascalCase" in dna
    assert "DO NOT edit or delete existing migration files" in dna
