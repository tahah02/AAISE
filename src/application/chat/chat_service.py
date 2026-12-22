import json
import logging
import uuid
from typing import Any, Literal

from sqlalchemy.orm import Session

from src.application.guardrails.output_guardrail import OutputGuardrailService, OutputSafetyError
from src.infrastructure.db.models import ConversationORM, MessageORM

logger = logging.getLogger(__name__)

_SAFE_BLOCKED_OUTPUT_REFUSAL = (
    "**Security Policy**: Response blocked prior to persistence due to potential system-prompt leakage "
    "or unsafe directive compliance."
)


def _resolve_chat_output_type(
    sender_type: str,
    agent_id: str | None = None,
) -> Literal["chat", "spec", "code", "diagnostic"]:
    combined = f"{sender_type} {agent_id or ''}".strip().lower()
    if any(k in combined for k in ("agent1", "agent 1", "doc_reviewer", "documentation")):
        return "spec"
    if any(k in combined for k in ("agent2", "agent 2", "agent3", "agent 3", "mock", "main_coding", "coder")):
        return "code"
    if any(k in combined for k in ("agent4", "agent 4", "agent5", "agent 5", "qa", "security")):
        return "diagnostic"
    return "chat"


def save_chat_message(
    db: Session,
    project_id: uuid.UUID,
    sender_type: str,
    content: str,
    agent_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> MessageORM:
    safe_content = content
    safe_metadata = dict(metadata) if metadata else None

    if sender_type.strip().lower() != "user" and content:
        out_type = _resolve_chat_output_type(sender_type, agent_id=agent_id)
        try:
            safe_content = OutputGuardrailService.validate_agent_output(content, output_type=out_type)
        except OutputSafetyError as exc:
            logger.warning(
                "Blocked unsafe chat message prior to DB persist: sender=%s output_type=%s rule=%s",
                sender_type,
                out_type,
                exc.matched_rule,
            )
            safe_content = _SAFE_BLOCKED_OUTPUT_REFUSAL
            safe_metadata = {
                **(safe_metadata or {}),
                "guardrail_blocked": True,
                "category": "PROMPT_LEAKAGE" if out_type in ("chat", "spec") else "UNSAFE_OUTPUT",
                "rule": exc.matched_rule or "OUTPUT_SAFETY_BLOCK",
            }

    conv = db.query(ConversationORM).filter_by(project_id=project_id).first()
    if not conv:
        conv = ConversationORM(project_id=project_id, title=str(project_id))
        db.add(conv)
        db.flush()

    msg = MessageORM(
        conversation_id=conv.id,
        sender_type=sender_type,
        agent_id=agent_id,
        content=safe_content,
        metadata_json=json.dumps(safe_metadata) if safe_metadata else None,
    )
    db.add(msg)
    db.commit()
    return msg
