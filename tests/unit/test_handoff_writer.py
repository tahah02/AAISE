from src.application.orchestration.handoff_writer import write_project_handoff_docs


def test_writes_status_tracking_and_handoff_docs_and_appends_history(tmp_path):
    state_v1 = {
        "workflow_run_id": "run-1",
        "current_phase": "SPEC_APPROVAL",
        "target_framework": "PYTHON_FASTAPI",
        "spec_approved": False,
        "is_completed": False,
    }
    created = write_project_handoff_docs(
        workspace_path=tmp_path,
        state=state_v1,
        project_name="OrdersAPI",
        step_summary="Agent 1 generated TDD & Test Spec",
        files_touched=["docs/TECHNICAL_DESIGN.md"],
    )
    assert created == ["docs/STATUS.md", "docs/TRACKING.md", "docs/HANDOFF.md"]
    assert (tmp_path / "docs" / "STATUS.md").exists()
    assert (tmp_path / "docs" / "TRACKING.md").exists()
    assert (tmp_path / "docs" / "HANDOFF.md").exists()

    handoff_v1 = (tmp_path / "docs" / "HANDOFF.md").read_text(encoding="utf-8")
    assert "SPEC_APPROVAL" in handoff_v1
    assert "Approve & Continue" in handoff_v1

    # Second session run with QA defects should append to TRACKING.md and update HANDOFF.md
    state_v2 = {
        "workflow_run_id": "run-2",
        "current_phase": "QA_VERIFICATION",
        "target_framework": "PYTHON_FASTAPI",
        "spec_approved": True,
        "code_approved": True,
        "build_success": True,
        "qa_status": "FAILED",
        "qa_passed_count": 4,
        "qa_failed_count": 1,
        "active_defects": [{"test_key": "IT-03", "details": "Expected 409 Conflict, got 500"}],
        "is_completed": False,
    }
    write_project_handoff_docs(
        workspace_path=tmp_path,
        state=state_v2,
        project_name="OrdersAPI",
        step_summary="Agent 4 QA found 1 defect",
    )

    tracking = (tmp_path / "docs" / "TRACKING.md").read_text(encoding="utf-8")
    assert "Agent 1 generated TDD & Test Spec" in tracking
    assert "Agent 4 QA found 1 defect" in tracking

    handoff_v2 = (tmp_path / "docs" / "HANDOFF.md").read_text(encoding="utf-8")
    assert "IT-03" in handoff_v2
    assert "Remediate the open QA defects" in handoff_v2
