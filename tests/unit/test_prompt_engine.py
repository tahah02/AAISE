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
