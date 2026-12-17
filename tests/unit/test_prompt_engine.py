import pytest
from src.application.prompt_engine.wrapper import PromptEngineWrapper, prompt_wrapper
from src.domain.enums import AgentType


def test_prompt_wrapper_singleton_initialization():
    assert prompt_wrapper is not None
    assert isinstance(prompt_wrapper, PromptEngineWrapper)


def test_prompt_wrapper_get_all_agent_system_prompts():
    agents = [
        AgentType.DOC_REVIEWER,
        AgentType.MOCK_DEVELOPER,
        AgentType.MAIN_CODING,
        AgentType.QA_ENGINEER,
        AgentType.SECURITY_REVIEWER,
    ]
    for agent in agents:
        prompt = prompt_wrapper.get_system_prompt(agent)
        assert isinstance(prompt, str)
        assert len(prompt.strip()) > 50

    # String keys
    for key in ["doc_reviewer", "mock_developer", "main_coder", "qa_engineer", "security_reviewer"]:
        prompt = prompt_wrapper.get_system_prompt(key)
        assert isinstance(prompt, str)
        assert len(prompt.strip()) > 50


def test_prompt_wrapper_unknown_agent_fallback():
    assert prompt_wrapper.get_system_prompt("non_existent_agent") == ""


def test_prompt_wrapper_build_doc_reviewer_tdd_prompt():
    prompt = prompt_wrapper.build_doc_reviewer_tdd_prompt(
        framework="DOTNET_CSHARP",
        tdd_user_content="Design banking architecture",
        input_text="Build Banking Core API",
    )
    assert "Design banking architecture" in prompt
    assert "Generate the complete, exhaustive, production-grade Technical Design Document" in prompt
    assert "SqlitePragmaInterceptor" in prompt


def test_prompt_wrapper_build_doc_reviewer_test_prompt():
    prompt = prompt_wrapper.build_doc_reviewer_test_prompt(
        framework="DOTNET_CSHARP",
        test_user_content="Generate integration and unit tests",
        tech_design="# Banking Architecture TDD",
    )
    assert "Generate integration and unit tests" in prompt
    assert "# Banking Architecture TDD" in prompt
    assert "10 to 14 essential tests" in prompt
    assert "docs/XUNIT_TEST_SPEC.md" in prompt


def test_prompt_wrapper_build_mock_developer_user_prompt():
    prompt = prompt_wrapper.build_mock_developer_user_prompt(
        workspace_tdd="# Vendor TDD Spec"
    )
    assert "# Vendor TDD Spec" in prompt
    assert "FastAPI mock vendor server" in prompt


def test_prompt_wrapper_get_coder_prompt_for_framework():
    csharp_prompt = prompt_wrapper.get_coder_prompt_for_framework("C# (.NET 8)")
    assert "ASP.NET Core Web API" in csharp_prompt
    assert "using Microsoft.AspNetCore.Mvc;" in csharp_prompt
    assert "SqlitePragmaInterceptor" in csharp_prompt

    python_prompt = prompt_wrapper.get_coder_prompt_for_framework("Python (FastAPI)")
    assert "Python FastAPI" in python_prompt

    ts_prompt = prompt_wrapper.get_coder_prompt_for_framework("TypeScript (Express)")
    assert "Next.js 15" in ts_prompt or "TypeScript" in ts_prompt

    # Fallback to default
    default_prompt = prompt_wrapper.get_coder_prompt_for_framework("Unknown Framework")
    assert "Python FastAPI" in default_prompt


def test_prompt_wrapper_reload():
    prompt_wrapper.reload()
    prompt = prompt_wrapper.get_system_prompt(AgentType.MAIN_CODING)
    assert "Agent 3: Main Coding Agent" in prompt


def test_prompt_wrapper_mock_developer_multi_framework_and_mixed_stack():
    import uuid
    from src.ports.agent import AgentContext

    cs_prompt = prompt_wrapper.get_mock_developer_prompt_for_framework("DOTNET_CSHARP")
    assert "ASP.NET Core Web API" in cs_prompt
    assert "DYNAMIC PORT RULE" in cs_prompt
    assert "mock-vendor-api.Tests" in cs_prompt

    py_prompt = prompt_wrapper.get_mock_developer_prompt_for_framework("PYTHON_FASTAPI")
    assert "Python FastAPI" in py_prompt
    assert "DYNAMIC PORT RULE" in py_prompt
    assert "test_mock_api.py" in py_prompt

    node_prompt = prompt_wrapper.get_mock_developer_prompt_for_framework("NODE_EXPRESS")
    assert "Node.js / Express" in node_prompt
    assert "process.env.PORT" in node_prompt
    assert "server.test.js" in node_prompt

    # Mixed-stack: project is C#, mock_framework override is Python FastAPI
    ctx = AgentContext(
        project_id=uuid.uuid4(),
        task_id=uuid.uuid4(),
        agent_execution_id=uuid.uuid4(),
        workspace_path=".",
        target_framework="DOTNET_CSHARP",
        additional_metadata={"mock_framework": "PYTHON_FASTAPI"},
    )
    resolved = prompt_wrapper.get_system_prompt(AgentType.MOCK_DEVELOPER, ctx)
    assert "Python FastAPI" in resolved

    user_prompt = prompt_wrapper.build_mock_developer_user_prompt(
        workspace_tdd="# Vendor TDD",
        target_framework="DOTNET_CSHARP",
        test_spec="MT-01: Verify valid account",
    )
    assert "ASP.NET Core Web API" in user_prompt
    assert "MT-01: Verify valid account" in user_prompt



def test_qa_and_coder_prompts_prevent_truncation_and_addforwardedheaders_cs1061():
    qa_p = prompt_wrapper.get_system_prompt(AgentType.QA_ENGINEER)
    assert "no `test_files`" in qa_p or "NOT include `test_files`" in qa_p or "do NOT include `test_files`" in qa_p
    assert "DISTINCT RECORD PER POSITIVE CREATION TEST" in qa_p
    assert "GET QUERY PARAMETERS IN ENDPOINT" in qa_p
    cs_p = prompt_wrapper.get_coder_prompt_for_framework("DOTNET_CSHARP")
    assert "Configure<ForwardedHeadersOptions>" in cs_p
    assert "AddForwardedHeaders" in cs_p
    assert "ConnectionEndEventData" in cs_p
    assert "AddInterceptors(new SqlitePragmaInterceptor())" in cs_p
    assert "Pooling=False" in cs_p
    assert "CRITICAL SEED ISOLATION RULE" in cs_p
    assert "STRICT 1-TO-1 SPEC SCENARIO FIDELITY" in cs_p
    assert "UT-03 UTC DateTime Converter" not in cs_p
    tdd_p = prompt_wrapper.build_doc_reviewer_tdd_prompt("DOTNET_CSHARP", "Add beneficiary with 1LINK vendor")
    assert "AT LEAST FOUR (4)" in tdd_p
    long_tdd = ("# Header\n" + ("A" * 8000) + "\n## 3.2 Mock Vendor\nPK33SCBL0000001234567801")
    test_p = prompt_wrapper.build_doc_reviewer_test_prompt("DOTNET_CSHARP", "SRS", long_tdd)
    assert "PK33SCBL0000001234567801" in test_p


def test_qa_prompt_emits_test_plan_without_simulated_status():
    qa_p = prompt_wrapper.get_system_prompt(AgentType.QA_ENGINEER)
    assert '"test_plan"' in qa_p
    assert '"actual_status": 201' not in qa_p
    assert '"status": "PASSED"' not in qa_p
    assert "STRICT TEST-PLAN-ONLY OUTPUT" in qa_p


def test_doc_reviewer_tdd_prompt_is_stack_aware_and_test_ids_aligned():
    py_tdd = prompt_wrapper.build_doc_reviewer_tdd_prompt("PYTHON_FASTAPI", "Build Transfer API")
    assert "SQLAlchemy 2.x" in py_tdd
    assert "Pydantic v2" in py_tdd
    assert "EF Core" not in py_tdd
    assert "Program.cs" not in py_tdd
    assert "SqlitePragmaInterceptor" not in py_tdd

    cs_tdd = prompt_wrapper.build_doc_reviewer_tdd_prompt("DOTNET_CSHARP", "Build Transfer API")
    assert "SqlitePragmaInterceptor" in cs_tdd
    assert "Program.cs" in cs_tdd

    cs_coder = prompt_wrapper.get_coder_prompt_for_framework("DOTNET_CSHARP")
    assert "UT-01..UT-12" not in cs_coder
    assert "IT-01..IT-14" not in cs_coder
    assert "exact test IDs" in cs_coder
