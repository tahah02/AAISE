import uuid
import pytest

from src.domain.workflow_state import WorkflowState
from src.infrastructure.orchestration.graph_builder import WorkflowGraphBuilder


def test_full_5_agent_workflow_execution():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer", "security_status": "PASSED"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Build full system",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": True,
            "QA_ENGINEER": True,
            "SECURITY_REVIEWER": True,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" in visited_nodes
    assert "main_coder" in visited_nodes
    assert final_state["qa_status"] == "PASSED"
    assert final_state["security_status"] == "PASSED"


def test_skip_agent_2_mock_developer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer", "security_status": "PASSED"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Standalone CRUD API without mock vendor",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": False,
            "QA_ENGINEER": True,
            "SECURITY_REVIEWER": True,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" not in visited_nodes  # Skipped!
    assert "main_coder" in visited_nodes


def test_skip_agent_2_when_enabled_in_config_but_tdd_requires_mock_is_false():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer", "security_status": "PASSED"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    # MOCK_DEVELOPER is True in config, BUT TDD set requires_mock_vendor = False
    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Student Registration SRS where Agent 2 is out of scope",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": True,
            "QA_ENGINEER": True,
            "SECURITY_REVIEWER": True,
        },
        "requires_mock_vendor": False,
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" not in visited_nodes  # Dynamic TDD bypass!
    assert "main_coder" in visited_nodes


def test_skip_qa_and_security_reports_honest_status():
    visited_nodes = []

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=lambda s: {**s, "current_phase": "doc_reviewer"},
        mock_developer_fn=lambda s: {**s, "current_phase": "mock_developer"},
        main_coder_fn=lambda s: {**s, "current_phase": "main_coder"},
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Rapid prototype without QA or Security",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": False,
            "QA_ENGINEER": False,
            "SECURITY_REVIEWER": False,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    # Honest audit reporting verified
    assert final_state["qa_status"] == "SKIPPED"
    assert final_state["security_status"] == "NOT_SCANNED"


def test_qa_defect_remediation_loop():
    coder_calls = 0

    def coder_fn(state):
        nonlocal coder_calls
        coder_calls += 1
        return {**state, "current_phase": "main_coder"}

    def qa_fn(state):
        # Fail first time, pass second time
        if state.get("defect_remediation_count", 0) == 0:
            return {**state, "current_phase": "qa_engineer", "qa_status": "FAILED"}
        return {**state, "current_phase": "qa_engineer", "qa_status": "PASSED"}

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=lambda s: {**s, "current_phase": "doc_reviewer"},
        main_coder_fn=coder_fn,
        qa_engineer_fn=qa_fn,
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Buggy feature to test loop",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": False,
            "QA_ENGINEER": True,
            "SECURITY_REVIEWER": False,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    # Coder should have been called twice: initial execution + 1 remediation loop
    assert coder_calls == 2
    assert final_state["qa_status"] == "PASSED"
    assert final_state["defect_remediation_count"] == 1


def test_remediation_loop_hard_cap_at_two_cycles():
    coder_calls = 0
    qa_calls = 0

    def coder_fn(state):
        nonlocal coder_calls
        coder_calls += 1
        return {**state, "current_phase": "main_coder"}

    def qa_fn(state):
        nonlocal qa_calls
        qa_calls += 1
        # Always fail QA to force max remediation attempts
        return {**state, "current_phase": "qa_engineer", "qa_status": "FAILED"}

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=lambda s: {**s, "current_phase": "doc_reviewer"},
        main_coder_fn=coder_fn,
        qa_engineer_fn=qa_fn,
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Persistent defect test",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "MOCK_DEVELOPER": False,
            "QA_ENGINEER": True,
            "SECURITY_REVIEWER": False,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    # Must complete workflow and terminate remediation without infinite loop
    assert final_state["is_completed"] is True
    # Initial run (1) + Max 2 remediations = Exactly 3 coder calls (never 4 or more!)
    assert coder_calls == 3
    # Exactly 3 QA runs (1 initial + 2 after remediation)
    assert qa_calls == 3
    # Defect remediation count must be capped strictly at 2
    assert final_state["defect_remediation_count"] == 2



def test_skip_agent_1_doc_reviewer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer", "security_status": "PASSED"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Direct code build skipping Agent 1",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "enabled_agents": {
            "AGENT_1": False,
            "DOC_REVIEWER": False,
            "AGENT_2": False,
            "MOCK_DEVELOPER": False,
            "AGENT_3": True,
            "MAIN_CODING": True,
            "AGENT_4": True,
            "QA_ENGINEER": True,
            "AGENT_5": True,
            "SECURITY_REVIEWER": True,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    assert "doc_reviewer" not in visited_nodes  # Skipped!
    assert "mock_developer" not in visited_nodes
    assert "main_coder" in visited_nodes
    assert final_state["qa_status"] == "PASSED"
    assert final_state["security_status"] == "PASSED"


def test_skip_agent_3_main_coder():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=lambda s: {**s, "current_phase": "security_reviewer", "security_status": "PASSED"},
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )

    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Spec review and Mock API only (Agent 3 skipped)",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "requires_mock_vendor": True,
        "enabled_agents": {
            "AGENT_1": True,
            "DOC_REVIEWER": True,
            "AGENT_2": True,
            "MOCK_DEVELOPER": True,
            "AGENT_3": False,
            "MAIN_CODING": False,
            "AGENT_4": True,
            "QA_ENGINEER": True,
            "AGENT_5": False,
            "SECURITY_REVIEWER": False,
        },
        "defect_remediation_count": 0,
    }

    final_state = graph.invoke(initial_state)

    assert final_state["is_completed"] is True
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" in visited_nodes
    assert "main_coder" not in visited_nodes  # Skipped!
    assert final_state["qa_status"] == "PASSED"
    assert final_state["security_status"] == "NOT_SCANNED"


def test_pause_after_agent_1_doc_reviewer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
    )
    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Test Agent 1 pause",
        "spec_approved": False,  # Human has not approved yet
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True},
    }

    final_state = graph.invoke(initial_state)

    # Must execute Agent 1 and stop at spec_approval_gate (pause at END)
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" not in visited_nodes
    assert "main_coder" not in visited_nodes
    assert final_state.get("is_completed") is not True


def test_pause_after_agent_2_mock_developer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
    )
    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Test Agent 2 pause",
        "spec_approved": True,
        "mock_approved": False,  # Human has not approved Agent 2 yet
        "requires_mock_vendor": True,
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True},
    }

    final_state = graph.invoke(initial_state)

    # Must execute Agent 1 and Agent 2, but stop at mock_approval_gate
    assert "doc_reviewer" in visited_nodes
    assert "mock_developer" in visited_nodes
    assert "main_coder" not in visited_nodes
    assert final_state.get("is_completed") is not True


def test_pause_after_agent_3_main_coder():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=make_fn("qa_engineer"),
    )
    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Test Agent 3 pause",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": False,  # Human has not approved Agent 3 yet
        "requires_mock_vendor": False,
        "enabled_agents": {"AGENT_1": True, "AGENT_2": False, "AGENT_3": True, "AGENT_4": True},
    }

    final_state = graph.invoke(initial_state)

    # Must execute Agent 3, but stop at code_approval_gate
    assert "main_coder" in visited_nodes
    assert "qa_engineer" not in visited_nodes
    assert final_state.get("is_completed") is not True


def test_pause_after_agent_4_qa_engineer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=make_fn("security_reviewer"),
    )
    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Test Agent 4 pause",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": False,  # Human has not approved Agent 4 yet
        "enabled_agents": {"AGENT_1": True, "AGENT_3": True, "AGENT_4": True, "AGENT_5": True},
    }

    final_state = graph.invoke(initial_state)

    # Must execute QA, but stop at qa_approval_gate
    assert "security_reviewer" not in visited_nodes
    assert final_state.get("is_completed") is not True


def test_pause_after_agent_5_security_reviewer():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        main_coder_fn=make_fn("main_coder"),
        qa_engineer_fn=lambda s: {**s, "current_phase": "qa_engineer", "qa_status": "PASSED"},
        security_reviewer_fn=make_fn("security_reviewer"),
        release_gate_fn=lambda s: {**s, "current_phase": "RELEASE", "is_completed": True},
    )
    graph = builder.build_graph()

    initial_state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Test Agent 5 pause",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": False,  # Human has not approved Agent 5 yet
        "enabled_agents": {"AGENT_1": True, "AGENT_3": True, "AGENT_4": True, "AGENT_5": True},
    }

    final_state = graph.invoke(initial_state)

    # Must execute Security Reviewer, but stop before release promotion
    assert "security_reviewer" in visited_nodes
    assert final_state.get("is_completed") is not True


def test_route_entry_resumes_mock_development_directly_to_agent2():
    visited_nodes = []

    def make_fn(name):
        def fn(state):
            visited_nodes.append(name)
            return {**state, "current_phase": name}
        return fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=make_fn("doc_reviewer"),
        mock_developer_fn=make_fn("mock_developer"),
        main_coder_fn=make_fn("main_coder"),
    )
    graph = builder.build_graph()

    state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Requested Changes for MOCK_DEVELOPMENT: fix response schema",
        "current_phase": "MOCK_DEVELOPMENT",
        "spec_approved": True,
        "mock_approved": False,
        "requires_mock_vendor": True,
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True},
    }
    graph.invoke(state)
    assert visited_nodes == ["mock_developer"]


def test_code_approval_revision_for_mock_vendor_handoffs_to_agent2():
    from src.infrastructure.orchestration.graph_builder import route_after_code_approval

    # Mock-related feedback hands off to Agent 2 (mock_developer)
    state_mock: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Beneficiary app",
        "code_approved": False,
        "code_approval_comments": "Implement the Mock Vendor Banking API in mock-vendor-api repo",
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True},
    }
    assert route_after_code_approval(state_mock) == "mock_developer"

    # Normal channel-app feedback stays on Agent 3 (main_coder)
    state_channel: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Beneficiary app",
        "code_approved": False,
        "code_approval_comments": "Fix DTO validation rule on email field",
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True},
    }
    assert route_after_code_approval(state_channel) == "main_coder"


def test_failed_build_never_advances_to_qa_even_if_code_approved_true():
    from langgraph.graph import END
    from src.infrastructure.orchestration.graph_builder import route_after_code_approval

    state_failed_build: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Beneficiary app",
        "code_approved": True,
        "build_success": False,
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True, "AGENT_4": True},
    }
    assert route_after_code_approval(state_failed_build) == END


@pytest.mark.parametrize(
    "solo_key,expected_node",
    [
        ("agent1", "doc_reviewer"),
        ("agent2", "mock_developer"),
        ("agent3", "main_coder"),
        ("agent4", "qa_engineer"),
        ("agent5", "security_reviewer"),
    ],
)
def test_solo_agent_mode_runs_only_selected_agent_and_stops(solo_key, expected_node):
    called: list[str] = []

    def _rec(name: str):
        def _fn(state):
            called.append(name)
            return {**state, "current_phase": name}
        return _fn

    builder = WorkflowGraphBuilder(
        doc_reviewer_fn=_rec("doc_reviewer"),
        mock_developer_fn=_rec("mock_developer"),
        main_coder_fn=_rec("main_coder"),
        qa_engineer_fn=_rec("qa_engineer"),
        security_reviewer_fn=_rec("security_reviewer"),
        release_gate_fn=_rec("release_gate"),
    )
    graph = builder.build_graph()

    state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": f"Solo test for {solo_key}",
        "solo_agent": solo_key,
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": True,
        "security_approved": True,
        "requires_mock_vendor": True,
        "enabled_agents": {
            "AGENT_1": True,
            "AGENT_2": True,
            "AGENT_3": True,
            "AGENT_4": True,
            "AGENT_5": True,
        },
    }
    graph.invoke(state)
    assert called == [expected_node]


def test_qa_verification_request_changes_runs_coder_then_qa():
    visited = []

    def coder_fn(state):
        visited.append("main_coder")
        return {**state, "current_phase": "DEVELOPMENT", "build_success": True, "qa_approval_comments": None}

    def qa_fn(state):
        visited.append("qa_engineer")
        return {**state, "current_phase": "QA_VERIFICATION", "qa_status": "PASSED", "qa_approved": False}

    builder = WorkflowGraphBuilder(
        main_coder_fn=coder_fn,
        qa_engineer_fn=qa_fn,
    )
    graph = builder.build_graph()

    state: WorkflowState = {
        "project_id": str(uuid.uuid4()),
        "workflow_run_id": str(uuid.uuid4()),
        "user_requirement": "Requested Changes for QA_VERIFICATION: Fix the defects found by QA",
        "current_phase": "QA_VERIFICATION",
        "spec_approved": True,
        "mock_approved": True,
        "code_approved": True,
        "qa_approved": False,
        "qa_approval_comments": "Fix the defects found by QA",
        "defect_remediation_count": 2,
        "enabled_agents": {"AGENT_1": True, "AGENT_2": True, "AGENT_3": True, "AGENT_4": True, "AGENT_5": True},
    }
    graph.invoke(state)
    assert visited == ["main_coder", "qa_engineer"]




