import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.application.guardrails.limits import ExecutionLimitsGuard
from src.infrastructure.auth import get_current_user
from src.infrastructure.db.models import (
    AgentExecutionORM,
    AgentTaskORM,
    ConversationORM,
    HumanApprovalORM,
    LLMInvocationORM,
    MessageORM,
    ProjectORM,
    SecurityFindingORM,
    SecurityScanORM,
    TestCaseORM,
    TestResultORM,
    TestRunORM,
    TokenUsageORM,
    ToolExecutionORM,
    WorkflowRunORM,
    utc_now,
)
from src.infrastructure.db.session import get_db

router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(get_current_user)])


@router.get("/overview")
def get_analytics_overview(
    project_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project_query = db.query(ProjectORM)
    if project_id:
        project_query = project_query.filter(ProjectORM.id == project_id)
    total_projects = project_query.count()

    run_query = db.query(WorkflowRunORM)
    if project_id:
        run_query = run_query.filter(WorkflowRunORM.project_id == project_id)
    total_runs = run_query.count()

    # Invocations & Token usage
    token_base = (
        db.query(
            func.coalesce(func.sum(TokenUsageORM.total_tokens), 0).label("total_tokens"),
            func.coalesce(func.sum(TokenUsageORM.prompt_tokens), 0).label("prompt_tokens"),
            func.coalesce(func.sum(TokenUsageORM.completion_tokens), 0).label("completion_tokens"),
            func.coalesce(func.sum(TokenUsageORM.estimated_cost_usd), 0.0).label("total_cost"),
        )
        .select_from(TokenUsageORM)
        .join(LLMInvocationORM, TokenUsageORM.llm_invocation_id == LLMInvocationORM.id)
    )
    if project_id:
        token_base = (
            token_base.join(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
            .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
            .filter(AgentTaskORM.project_id == project_id)
        )
    token_row = token_base.first()
    total_tokens = int(token_row.total_tokens) if token_row else 0
    prompt_tokens = int(token_row.prompt_tokens) if token_row else 0
    completion_tokens = int(token_row.completion_tokens) if token_row else 0
    total_cost = float(token_row.total_cost) if token_row else 0.0

    # Invocations count & latency
    inv_base = db.query(
        func.count(LLMInvocationORM.id).label("inv_count"),
        func.coalesce(func.avg(LLMInvocationORM.latency_ms), 0.0).label("avg_latency"),
    )
    if project_id:
        inv_base = (
            inv_base.join(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
            .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
            .filter(AgentTaskORM.project_id == project_id)
        )
    inv_row = inv_base.first()
    total_invocations = int(inv_row.inv_count) if inv_row else 0
    avg_latency_ms = round(float(inv_row.avg_latency), 1) if inv_row else 0.0

    # QA Test runs
    qa_run_base = db.query(TestRunORM)
    if project_id:
        qa_run_base = qa_run_base.filter(TestRunORM.project_id == project_id)
    qa_runs = qa_run_base.all()
    qa_total_runs = len(qa_runs)
    qa_passed_runs = sum(1 for r in qa_runs if r.status == "PASSED")
    qa_failed_runs = sum(1 for r in qa_runs if r.status == "FAILED")

    # QA Test results
    res_base = db.query(TestResultORM).join(TestRunORM, TestResultORM.test_run_id == TestRunORM.id)
    if project_id:
        res_base = res_base.filter(TestRunORM.project_id == project_id)
    all_results = res_base.all()
    qa_total_tests = len(all_results)
    qa_passed_tests = sum(1 for r in all_results if r.status == "PASSED")
    qa_failed_tests = sum(1 for r in all_results if r.status == "FAILED")
    qa_pass_rate = round((qa_passed_tests / qa_total_tests * 100), 1) if qa_total_tests > 0 else 0.0

    # Security
    sec_base = db.query(SecurityScanORM)
    if project_id:
        sec_base = sec_base.filter(SecurityScanORM.project_id == project_id)
    scans = sec_base.all()
    sec_total_scans = len(scans)
    sec_passed_scans = sum(1 for s in scans if s.status == "PASSED")

    finding_base = db.query(SecurityFindingORM).join(SecurityScanORM, SecurityFindingORM.security_scan_id == SecurityScanORM.id)
    if project_id:
        finding_base = finding_base.filter(SecurityScanORM.project_id == project_id)
    all_findings = finding_base.all()
    sec_critical = sum(1 for f in all_findings if f.severity.upper() == "CRITICAL")
    sec_high = sum(1 for f in all_findings if f.severity.upper() == "HIGH")
    sec_medium = sum(1 for f in all_findings if f.severity.upper() == "MEDIUM")
    sec_low = sum(1 for f in all_findings if f.severity.upper() == "LOW")

    # Approvals
    app_base = db.query(HumanApprovalORM).join(WorkflowRunORM, HumanApprovalORM.workflow_run_id == WorkflowRunORM.id)
    if project_id:
        app_base = app_base.filter(WorkflowRunORM.project_id == project_id)
    approvals = app_base.all()
    app_total = len(approvals)
    app_pending = sum(1 for a in approvals if a.status == "PENDING")
    app_approved = sum(1 for a in approvals if a.status == "APPROVED")
    app_rejected = sum(1 for a in approvals if a.status == "REJECTED")

    # Project-level breakdown summary
    proj_summary = []
    all_projs = db.query(ProjectORM).order_by(ProjectORM.name.asc()).all()
    for p in all_projs:
        tok_q = (
            db.query(func.coalesce(func.sum(TokenUsageORM.total_tokens), 0))
            .select_from(TokenUsageORM)
            .join(LLMInvocationORM, TokenUsageORM.llm_invocation_id == LLMInvocationORM.id)
            .join(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
            .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
            .filter(AgentTaskORM.project_id == p.id)
            .scalar()
        )
        inv_q = (
            db.query(func.count(LLMInvocationORM.id))
            .select_from(LLMInvocationORM)
            .join(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
            .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
            .filter(AgentTaskORM.project_id == p.id)
            .scalar()
        )
        proj_summary.append({
            "id": str(p.id),
            "name": p.name,
            "target_framework": p.target_framework,
            "tokens": int(tok_q or 0),
            "invocations": int(inv_q or 0),
        })

    # Layer 6 Monitoring: Guardrail event traces & proactive drift alerts
    guardrail_q = (
        db.query(MessageORM, ProjectORM)
        .join(ConversationORM, MessageORM.conversation_id == ConversationORM.id)
        .join(ProjectORM, ConversationORM.project_id == ProjectORM.id)
        .filter(MessageORM.metadata_json.like('%"guardrail_blocked": true%'))
    )
    if project_id:
        guardrail_q = guardrail_q.filter(ConversationORM.project_id == project_id)
    guardrail_rows = guardrail_q.order_by(MessageORM.created_at.desc()).limit(100).all()
    guardrail_blocks = len(guardrail_rows)

    category_counts: dict[str, int] = {}
    guardrail_events: list[dict[str, Any]] = []
    for msg_row, proj_row in guardrail_rows:
        meta = {}
        try:
            meta = json.loads(msg_row.metadata_json or "{}")
        except (json.JSONDecodeError, TypeError, ValueError):
            meta = {}
        category = str(meta.get("category") or "POLICY_VIOLATION").upper()
        category_counts[category] = category_counts.get(category, 0) + 1
        layer = (
            "L5: High-Risk Guard"
            if any(k in category for k in ("SSRF", "REMOTE", "EXFIL", "PUSH"))
            else "L4: Output Guards"
            if "OUTPUT" in category or "DESTRUCTIVE" in category
            else "L2: Tool Gate"
            if "TOOL" in category or "PATH" in category
            else "L1: Input Guards"
        )
        guardrail_events.append({
            "id": str(msg_row.id),
            "project_id": str(proj_row.id),
            "project_name": proj_row.name,
            "category": category,
            "layer": layer,
            "reason": (msg_row.content or "Blocked by safety guardrails.").strip()[:400],
            "created_at": msg_row.created_at.isoformat() if msg_row.created_at else None,
        })

    # Drift metrics (per-project or global)
    max_tokens_limit = ExecutionLimitsGuard.get_max_project_tokens()
    max_cost_limit = ExecutionLimitsGuard.get_max_project_cost_usd()
    if project_id:
        snap = ExecutionLimitsGuard.get_project_budget_snapshot(db, project_id)
        drift_tokens_used = snap.used_tokens
        drift_tokens_limit = snap.max_tokens
        drift_cost_used = round(snap.used_cost_usd, 6)
        drift_cost_limit = snap.max_cost_usd
    else:
        drift_tokens_used = total_tokens
        drift_tokens_limit = max_tokens_limit * max(total_projects, 1)
        drift_cost_used = round(total_cost, 6)
        drift_cost_limit = round(max_cost_limit * max(total_projects, 1), 2)

    token_drift_pct = round((drift_tokens_used / drift_tokens_limit) * 100, 1) if drift_tokens_limit > 0 else 0.0
    cost_drift_pct = round((drift_cost_used / drift_cost_limit) * 100, 1) if drift_cost_limit > 0 else 0.0
    qa_baseline_pct = 80.0
    qa_drift_delta_pct = round(qa_pass_rate - qa_baseline_pct, 1) if qa_total_tests > 0 else 0.0
    qa_drift_status = "NO_DATA" if qa_total_tests == 0 else ("DRIFT" if qa_pass_rate < qa_baseline_pct else "NOMINAL")
    sec_drift_status = "AT_RISK" if (sec_critical + sec_high) > 0 else "CLEAN"

    alerts: list[dict[str, str]] = []
    if guardrail_blocks > 0:
        alerts.append({
            "severity": "WARNING" if guardrail_blocks < 3 else "CRITICAL",
            "category": "GUARDRAIL_BLOCKED",
            "message": f"{guardrail_blocks} hostile or policy-violating request(s) blocked by safety guardrails.",
        })
    if project_id and (token_drift_pct >= 80.0 or cost_drift_pct >= 80.0):
        pct = int(max(token_drift_pct, cost_drift_pct))
        alerts.append({
            "severity": "CRITICAL" if pct >= 100 else "WARNING",
            "category": "BUDGET_DRIFT",
            "message": f"Project resource budget at {pct}% ({drift_tokens_used:,}/{drift_tokens_limit:,} tokens, ${drift_cost_used:.4f}/${drift_cost_limit:.2f}).",
        })
    if qa_total_runs >= 2 and qa_pass_rate < 70.0:
        alerts.append({
            "severity": "WARNING",
            "category": "QA_FAILURE_DRIFT",
            "message": f"QA pass rate drifted to {qa_pass_rate}% across {qa_total_runs} runs ({qa_failed_tests} failed tests).",
        })
    if sec_critical > 0 or sec_high > 0:
        alerts.append({
            "severity": "CRITICAL",
            "category": "SECURITY_FINDINGS",
            "message": f"{sec_critical} CRITICAL and {sec_high} HIGH security vulnerability finding(s) detected.",
        })

    return {
        "total_projects": total_projects,
        "total_runs": total_runs,
        "tokens": {
            "total": total_tokens,
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "cost_usd": round(total_cost, 6),
            "invocations": total_invocations,
            "avg_latency_ms": avg_latency_ms,
            "avg_latency_sec": round(avg_latency_ms / 1000.0, 2),
        },
        "projects_summary": proj_summary,
        "qa": {
            "total_runs": qa_total_runs,
            "passed_runs": qa_passed_runs,
            "failed_runs": qa_failed_runs,
            "total_tests": qa_total_tests,
            "passed_tests": qa_passed_tests,
            "failed_tests": qa_failed_tests,
            "pass_rate_pct": qa_pass_rate,
        },
        "security": {
            "total_scans": sec_total_scans,
            "passed_scans": sec_passed_scans,
            "total_findings": len(all_findings),
            "critical": sec_critical,
            "high": sec_high,
            "medium": sec_medium,
            "low": sec_low,
        },
        "approvals": {
            "total": app_total,
            "pending": app_pending,
            "approved": app_approved,
            "rejected": app_rejected,
        },
        "guardrails": {
            "blocked_events": guardrail_blocks,
            "tool_executions": db.query(ToolExecutionORM).count() if not project_id else (
                db.query(ToolExecutionORM)
                .join(AgentExecutionORM, ToolExecutionORM.agent_execution_id == AgentExecutionORM.id)
                .join(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
                .filter(AgentTaskORM.project_id == project_id)
                .count()
            ),
            "by_category": category_counts,
            "events": guardrail_events,
        },
        "drift": {
            "token_used": drift_tokens_used,
            "token_limit": drift_tokens_limit,
            "token_drift_pct": token_drift_pct,
            "cost_used_usd": drift_cost_used,
            "cost_limit_usd": drift_cost_limit,
            "cost_drift_pct": cost_drift_pct,
            "qa_pass_rate_pct": qa_pass_rate,
            "qa_baseline_pct": qa_baseline_pct,
            "qa_drift_delta_pct": qa_drift_delta_pct,
            "qa_status": qa_drift_status,
            "security_critical_high": sec_critical + sec_high,
            "security_status": sec_drift_status,
        },
        "alerts": alerts,
    }


@router.get("/tokens")
def get_analytics_tokens(
    project_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    # Query all joined rows
    q = (
        db.query(
            LLMInvocationORM.id.label("inv_id"),
            LLMInvocationORM.provider,
            LLMInvocationORM.model_name,
            LLMInvocationORM.latency_ms,
            LLMInvocationORM.success,
            LLMInvocationORM.error_message,
            LLMInvocationORM.invoked_at,
            TokenUsageORM.prompt_tokens,
            TokenUsageORM.completion_tokens,
            TokenUsageORM.total_tokens,
            TokenUsageORM.estimated_cost_usd,
            AgentTaskORM.agent_name,
            AgentTaskORM.task_type,
            ProjectORM.id.label("project_id"),
            ProjectORM.name.label("project_name"),
            AgentExecutionORM.started_at.label("exec_started_at"),
            AgentExecutionORM.finished_at.label("exec_finished_at"),
        )
        .select_from(LLMInvocationORM)
        .outerjoin(TokenUsageORM, LLMInvocationORM.id == TokenUsageORM.llm_invocation_id)
        .outerjoin(AgentExecutionORM, LLMInvocationORM.agent_execution_id == AgentExecutionORM.id)
        .outerjoin(AgentTaskORM, AgentExecutionORM.agent_task_id == AgentTaskORM.id)
        .outerjoin(ProjectORM, AgentTaskORM.project_id == ProjectORM.id)
    )

    if project_id:
        q = q.filter(ProjectORM.id == project_id)

    q = q.order_by(LLMInvocationORM.invoked_at.desc())
    rows = q.limit(limit).all()

    # Aggregations
    by_provider: dict[str, dict[str, Any]] = {}
    by_model: dict[str, dict[str, Any]] = {}
    by_agent: dict[str, dict[str, Any]] = {}

    invocations = []
    tot_prompt = 0
    tot_completion = 0
    tot_tokens = 0
    tot_cost = 0.0

    for r in rows:
        p_toks = r.prompt_tokens or 0
        c_toks = r.completion_tokens or 0
        t_toks = r.total_tokens or (p_toks + c_toks)
        cost = float(r.estimated_cost_usd or 0.0)
        provider = r.provider or "unknown"
        model = r.model_name or "unknown"
        agent = r.agent_name or "AAISE Platform"

        tot_prompt += p_toks
        tot_completion += c_toks
        tot_tokens += t_toks
        tot_cost += cost

        # Provider group
        if provider not in by_provider:
            by_provider[provider] = {"provider": provider, "tokens": 0, "cost_usd": 0.0, "calls": 0, "total_latency_ms": 0}
        by_provider[provider]["tokens"] += t_toks
        by_provider[provider]["cost_usd"] += cost
        by_provider[provider]["calls"] += 1
        by_provider[provider]["total_latency_ms"] += (r.latency_ms or 0)

        # Model group
        if model not in by_model:
            by_model[model] = {"model": model, "provider": provider, "tokens": 0, "cost_usd": 0.0, "calls": 0}
        by_model[model]["tokens"] += t_toks
        by_model[model]["cost_usd"] += cost
        by_model[model]["calls"] += 1

        # Agent group
        if agent not in by_agent:
            by_agent[agent] = {"agent_name": agent, "tokens": 0, "cost_usd": 0.0, "calls": 0}
        by_agent[agent]["tokens"] += t_toks
        by_agent[agent]["cost_usd"] += cost
        by_agent[agent]["calls"] += 1

        # Compute task execution duration vs LLM inference latency
        task_duration_sec = None
        task_duration_label = None
        if r.exec_started_at:
            now = utc_now()
            finish_dt = r.exec_finished_at or (r.invoked_at if r.invoked_at else now)
            start_naive = r.exec_started_at.replace(tzinfo=None) if r.exec_started_at.tzinfo else r.exec_started_at
            finish_naive = finish_dt.replace(tzinfo=None) if finish_dt.tzinfo else finish_dt
            raw_elapsed = (finish_naive - start_naive).total_seconds()
            if 0.1 <= raw_elapsed <= 3600:
                task_duration_sec = round(raw_elapsed, 1)
                if task_duration_sec >= 60:
                    task_duration_label = f"{int(task_duration_sec // 60)}m {int(task_duration_sec % 60)}s"
                else:
                    task_duration_label = f"{task_duration_sec}s"

        llm_latency_sec = round((r.latency_ms or 0) / 1000.0, 2)
        effective_duration_label = task_duration_label if task_duration_label else f"{llm_latency_sec}s"

        invocations.append({
            "id": str(r.inv_id),
            "provider": provider,
            "model_name": model,
            "latency_ms": r.latency_ms or 0,
            "latency_sec": task_duration_sec if task_duration_sec else llm_latency_sec,
            "llm_latency_sec": llm_latency_sec,
            "task_duration_sec": task_duration_sec,
            "task_duration_label": effective_duration_label,
            "success": r.success,
            "error_message": r.error_message,
            "prompt_tokens": p_toks,
            "completion_tokens": c_toks,
            "total_tokens": t_toks,
            "cost_usd": round(cost, 6),
            "invoked_at": r.invoked_at.isoformat() if r.invoked_at else None,
            "agent_name": agent,
            "task_type": r.task_type,
            "project_id": str(r.project_id) if r.project_id else None,
            "project_name": r.project_name or "N/A",
        })

    # Finalize provider averages
    provider_list = []
    for p_data in by_provider.values():
        calls = p_data["calls"]
        provider_list.append({
            "provider": p_data["provider"],
            "tokens": p_data["tokens"],
            "cost_usd": round(p_data["cost_usd"], 6),
            "calls": calls,
            "avg_latency_ms": round(p_data["total_latency_ms"] / calls, 1) if calls > 0 else 0,
        })

    model_list = [
        {
            "model": m["model"],
            "provider": m["provider"],
            "tokens": m["tokens"],
            "cost_usd": round(m["cost_usd"], 6),
            "calls": m["calls"],
        }
        for m in by_model.values()
    ]

    agent_list = [
        {
            "agent_name": a["agent_name"],
            "tokens": a["tokens"],
            "cost_usd": round(a["cost_usd"], 6),
            "calls": a["calls"],
        }
        for a in by_agent.values()
    ]

    return {
        "totals": {
            "prompt_tokens": tot_prompt,
            "completion_tokens": tot_completion,
            "total_tokens": tot_tokens,
            "cost_usd": round(tot_cost, 6),
            "calls": len(rows),
        },
        "by_provider": sorted(provider_list, key=lambda x: x["tokens"], reverse=True),
        "by_model": sorted(model_list, key=lambda x: x["tokens"], reverse=True),
        "by_agent": sorted(agent_list, key=lambda x: x["tokens"], reverse=True),
        "invocations": invocations,
    }


@router.get("/qa-reports")
def get_analytics_qa_reports(
    project_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = (
        db.query(TestRunORM, ProjectORM.name.label("project_name"))
        .outerjoin(ProjectORM, TestRunORM.project_id == ProjectORM.id)
    )
    if project_id:
        q = q.filter(TestRunORM.project_id == project_id)

    runs = q.order_by(TestRunORM.executed_at.desc()).limit(limit).all()

    run_list = []
    for run, proj_name in runs:
        # Load results with test case info
        results = (
            db.query(TestResultORM, TestCaseORM)
            .outerjoin(TestCaseORM, TestResultORM.test_case_id == TestCaseORM.id)
            .filter(TestResultORM.test_run_id == run.id)
            .all()
        )
        res_list = []
        for res, tc in results:
            res_list.append({
                "id": str(res.id),
                "test_key": tc.test_key if tc else "TC",
                "category": tc.category if tc else "API",
                "endpoint": tc.endpoint if tc else "N/A",
                "http_method": tc.http_method if tc else "GET",
                "expected_status": tc.expected_status if tc else 200,
                "actual_status_code": res.actual_status_code,
                "status": res.status,
                "response_body": res.response_body,
            })

        run_list.append({
            "id": str(run.id),
            "project_id": str(run.project_id),
            "project_name": proj_name or "AAISE Project",
            "execution_type": run.execution_type,
            "passed_count": run.passed_count,
            "failed_count": run.failed_count,
            "total_count": run.passed_count + run.failed_count,
            "status": run.status,
            "executed_at": run.executed_at.isoformat() if run.executed_at else None,
            "results": res_list,
        })

    return {"test_runs": run_list}


@router.get("/security")
def get_analytics_security(
    project_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = (
        db.query(SecurityScanORM, ProjectORM.name.label("project_name"))
        .outerjoin(ProjectORM, SecurityScanORM.project_id == ProjectORM.id)
    )
    if project_id:
        q = q.filter(SecurityScanORM.project_id == project_id)

    scans = q.order_by(SecurityScanORM.scanned_at.desc()).limit(limit).all()

    scan_list = []
    for scan, proj_name in scans:
        findings = (
            db.query(SecurityFindingORM)
            .filter(SecurityFindingORM.security_scan_id == scan.id)
            .order_by(SecurityFindingORM.severity.asc())
            .all()
        )
        findings_list = [
            {
                "id": str(f.id),
                "severity": f.severity,
                "vulnerability_type": f.vulnerability_type,
                "target_repo": f.target_repo,
                "file_path": f.file_path,
                "line_number": f.line_number,
                "description": f.description,
                "remediation_advice": f.remediation_advice,
                "status": f.status,
                "discovered_at": f.discovered_at.isoformat() if f.discovered_at else None,
            }
            for f in findings
        ]

        scan_list.append({
            "id": str(scan.id),
            "project_id": str(scan.project_id),
            "project_name": proj_name or "AAISE Project",
            "scanner_type": scan.scanner_type,
            "status": scan.status,
            "scanned_at": scan.scanned_at.isoformat() if scan.scanned_at else None,
            "findings_count": len(findings_list),
            "findings": findings_list,
        })

    return {"scans": scan_list}


@router.get("/approvals")
def get_analytics_approvals(
    project_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = (
        db.query(
            HumanApprovalORM,
            WorkflowRunORM.project_id,
            ProjectORM.name.label("project_name"),
        )
        .join(WorkflowRunORM, HumanApprovalORM.workflow_run_id == WorkflowRunORM.id)
        .outerjoin(ProjectORM, WorkflowRunORM.project_id == ProjectORM.id)
    )
    if project_id:
        q = q.filter(WorkflowRunORM.project_id == project_id)

    apps = q.order_by(HumanApprovalORM.requested_at.desc()).limit(limit).all()

    approval_list = []
    for app, proj_id, proj_name in apps:
        approval_list.append({
            "id": str(app.id),
            "workflow_run_id": str(app.workflow_run_id),
            "project_id": str(proj_id) if proj_id else None,
            "project_name": proj_name or "AAISE Project",
            "gate_type": app.gate_type,
            "status": app.status,
            "prompt_text": app.prompt_text,
            "reviewer_comments": app.reviewer_comments,
            "requested_at": app.requested_at.isoformat() if app.requested_at else None,
            "resolved_at": app.resolved_at.isoformat() if app.resolved_at else None,
        })

    return {"approvals": approval_list}
