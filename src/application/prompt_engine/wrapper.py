import importlib
from typing import Any
from src.domain.enums import AgentType
from src.ports.agent import AgentContext
from src.application.prompt_engine import vault


class PromptEngineWrapper:
    """
    In-process Prompt Wrapper Engine.
    Encapsulates all system prompts, framework templates, and dynamic assembly logic
    for all AAISE agents in a unified, compiled-ready module.
    """

    def get_system_prompt(self, agent_type: AgentType | str, context: AgentContext | None = None) -> str:
        """Retrieve the authoritative system prompt for the specified agent and context."""
        atype = agent_type.value if isinstance(agent_type, AgentType) else str(agent_type)
        framework = (context.target_framework if context else None) or "DOTNET_CSHARP"

        if atype in (AgentType.DOC_REVIEWER.value, "AGENT_1", "doc_reviewer"):
            return vault.build_doc_reviewer_system_prompt(framework)

        elif atype in (AgentType.MOCK_DEVELOPER.value, "AGENT_2", "mock_developer"):
            mock_framework = (
                (context.additional_metadata.get("mock_framework") if context and context.additional_metadata else None)
                or (context.target_framework if context else None)
                or "PYTHON_FASTAPI"
            )
            return vault.get_mock_developer_prompt_for_framework(mock_framework)

        elif atype in (AgentType.MAIN_CODING.value, "AGENT_3", "main_coder"):
            effective_framework = (
                (context.additional_metadata.get("subsystem_framework") if context and context.additional_metadata else None)
                or framework
            )
            return vault.get_coder_prompt_for_framework(effective_framework)

        elif atype in (AgentType.QA_ENGINEER.value, "AGENT_4", "qa_engineer"):
            return vault.QA_SYSTEM_PROMPT

        elif atype in (AgentType.SECURITY_REVIEWER.value, "AGENT_5", "security_reviewer"):
            return vault.SECURITY_SYSTEM_PROMPT

        return ""

    def reload(self) -> None:
        """Hot-reload the vault module to reflect live prompt edits during development."""
        global vault
        vault = importlib.reload(vault)

    # ------------------------------------------------------------------------
    # Agent 1: Doc Reviewer Helpers
    # ------------------------------------------------------------------------
    def build_doc_reviewer_tdd_prompt(
        self,
        framework: str,
        tdd_user_content: str,
        is_incremental: bool = False,
        existing_tdd: str = "",
        input_text: str = "",
        subsystem_framework: str = "TYPESCRIPT_NEXTJS",
    ) -> str:
        return vault.build_doc_reviewer_tdd_prompt(
            framework=framework,
            tdd_user_content=tdd_user_content,
            is_incremental=is_incremental,
            existing_tdd=existing_tdd,
            input_text=input_text,
            subsystem_framework=subsystem_framework,
        )

    def build_doc_reviewer_test_prompt(
        self,
        framework: str,
        test_user_content: str,
        tech_design: str,
        is_incremental: bool = False,
        existing_test_spec: str = "",
        subsystem_framework: str = "TYPESCRIPT_NEXTJS",
    ) -> str:
        return vault.build_doc_reviewer_test_prompt(
            framework=framework,
            test_user_content=test_user_content,
            tech_design=tech_design,
            is_incremental=is_incremental,
            existing_test_spec=existing_test_spec,
            subsystem_framework=subsystem_framework,
        )

    def get_doc_reviewer_test_system_prompt(self) -> str:
        return vault.DOC_REVIEWER_TEST_SYSTEM_PROMPT

    def get_doc_reviewer_critic_system_prompt(self) -> str:
        return vault.DOC_REVIEWER_CRITIC_SYSTEM_PROMPT

    def build_doc_reviewer_critic_prompt(
        self,
        source_requirements: str,
        tech_design: str,
        test_spec: str,
        framework: str,
        deterministic_findings: list[str] | None = None,
    ) -> str:
        return vault.build_doc_reviewer_critic_prompt(
            source_requirements=source_requirements,
            tech_design=tech_design,
            test_spec=test_spec,
            framework=framework,
            deterministic_findings=deterministic_findings,
        )

    # ------------------------------------------------------------------------
    # Agent 2: Mock Developer Helpers
    # ------------------------------------------------------------------------
    def build_mock_developer_user_prompt(
        self,
        workspace_tdd: str,
        target_framework: str = "PYTHON_FASTAPI",
        test_spec: str = "",
    ) -> str:
        return vault.build_mock_developer_user_prompt(
            workspace_tdd=workspace_tdd,
            target_framework=target_framework,
            test_spec=test_spec,
        )

    def get_mock_developer_prompt_for_framework(self, target_framework: str) -> str:
        return vault.get_mock_developer_prompt_for_framework(target_framework)

    # ------------------------------------------------------------------------
    # Agent 3: Main Coder Helpers
    # ------------------------------------------------------------------------
    def get_coder_prompt_for_framework(self, target_framework: str) -> str:
        return vault.get_coder_prompt_for_framework(target_framework)

    def build_supervisor_system_prompt(
        self,
        workspace_context: str,
        solo_agent: str | None = None,
        role_title: str = "",
        role_scope: str = "",
    ) -> str:
        return vault.build_supervisor_system_prompt(
            workspace_context=workspace_context,
            solo_agent=solo_agent,
            role_title=role_title,
            role_scope=role_scope,
        )


# Global singleton instance
prompt_wrapper = PromptEngineWrapper()
