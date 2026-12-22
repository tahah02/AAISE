import React from "react";
import { FlaskConical, Activity } from "lucide-react";
import type { ChatMessage } from "@/components/chat/types";

interface TestResultItem {
  id?: string;
  test_key?: string;
  http_method?: string;
  endpoint?: string;
  actual_status_code?: number | string;
  status?: string;
}

interface LiveQaRun {
  status: string;
  execution_type: string;
  passed_count: number;
  failed_count: number;
  results: TestResultItem[];
}

interface TestResultsTableProps {
  messages: ChatMessage[];
  liveQaRuns: LiveQaRun[];
  setShowAnalyticsModal: (show: boolean) => void;
}

export const TestResultsTable: React.FC<TestResultsTableProps> = ({
  messages,
  liveQaRuns,
  setShowAnalyticsModal,
}) => {
  const qaMsgs = messages.filter(
    (m) =>
      !m.isApprovalCard &&
      !m.approvalRequired &&
      !(m.text || "").startsWith("Human approval required") &&
      (m.sender === "agent4" || (m.text && m.text.includes("Independent QA Test Report")))
  );

  if (qaMsgs.length === 0) {
    if (liveQaRuns.length > 0) {
      const latestRun = liveQaRuns[0];
      const isFailed = latestRun.status === "FAILED";
      return (
        <div className="space-y-3">
          <div className="p-3 rounded-xl bg-[#16181d] border border-white/[0.08] space-y-2.5">
            <div className="flex items-center justify-between border-b border-white/[0.07] pb-2">
              <span className="font-medium text-zinc-200 flex items-center gap-1.5 text-xs">
                <FlaskConical className="h-3.5 w-3.5 text-purple-400" /> Agent 4 QA Run
              </span>
              <span
                className={`text-[10px] border px-2 py-0.5 rounded-full font-semibold ${
                  isFailed
                    ? "text-rose-400 bg-rose-500/10 border-rose-500/25"
                    : "text-emerald-400 bg-emerald-500/10 border-emerald-500/25"
                }`}
              >
                {latestRun.status}
              </span>
            </div>
            <div className="text-[11px] text-zinc-400 flex items-center justify-between">
              <span>
                Type: <strong className="text-zinc-200">{latestRun.execution_type}</strong>
              </span>
              <span>
                {latestRun.passed_count} Passed / {latestRun.failed_count} Failed
              </span>
            </div>
            <div className="space-y-1.5 pt-1 max-h-60 overflow-y-auto">
              {latestRun.results.map((res, idx) => (
                <div
                  key={res.id || idx}
                  className="p-2 rounded-md bg-[#0e0f13] border border-white/[0.06] text-[11px] font-mono flex items-center justify-between"
                >
                  <div className="flex items-center gap-1.5 truncate max-w-[200px]">
                    <span className="text-zinc-200 font-semibold">{res.test_key}</span>
                    <span className="text-zinc-500">[{res.http_method}]</span>
                    <span className="text-zinc-400 truncate">{res.endpoint}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className={res.status === "PASSED" ? "text-emerald-400" : "text-rose-400 font-semibold"}>
                      {res.actual_status_code}
                    </span>
                    <span
                      className={`text-[9px] px-1.5 py-0.5 rounded ${
                        res.status === "PASSED"
                          ? "bg-emerald-500/15 text-emerald-400"
                          : "bg-rose-500/15 text-rose-400"
                      }`}
                    >
                      {res.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setShowAnalyticsModal(true)}
              className="w-full mt-2 py-1.5 px-3 rounded-lg bg-white/[0.05] hover:bg-white/[0.09] border border-white/[0.09] text-zinc-200 text-[11px] font-medium flex items-center justify-center gap-1.5 transition cursor-pointer"
            >
              <Activity className="h-3 w-3" />
              View All Historical QA Reports
            </button>
          </div>
        </div>
      );
    }

    return (
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-zinc-500 text-[11.5px]">
        <FlaskConical className="h-7 w-7 text-zinc-600 mb-2" />
        No QA test results recorded yet.<br />
        When Agent 4 runs black-box contract testing, results will appear here.
      </div>
    );
  }

  const latestQa = qaMsgs[qaMsgs.length - 1];
  const qaText = latestQa.text || "";
  const qaUpper = qaText.toUpperCase();
  const isRunning =
    qaUpper.includes("RUNNING") ||
    qaUpper.includes("EXECUTING") ||
    qaUpper.includes("IN PROGRESS");
  const isSkipped = qaUpper.includes("SKIPPED");
  const isFailed = qaUpper.includes("FAILED");
  const isPassed = !isRunning && !isSkipped && !isFailed && qaUpper.includes("PASSED");

  const badgeClass = isRunning
    ? "text-amber-300 bg-amber-500/10 border-amber-500/25"
    : isSkipped
    ? "text-zinc-400 bg-white/[0.04] border-white/[0.08]"
    : isFailed
    ? "text-rose-400 bg-rose-500/10 border-rose-500/25"
    : isPassed
    ? "text-emerald-400 bg-emerald-500/10 border-emerald-500/25"
    : "text-zinc-400 bg-white/[0.04] border-white/[0.08]";
  const badgeText = isRunning
    ? "RUNNING"
    : isSkipped
    ? "SKIPPED"
    : isFailed
    ? "FAILED"
    : isPassed
    ? "PASSED"
    : "PENDING";

  const lines = qaText.split("\n");
  const tableRows = lines
    .filter((l) => l.trim().startsWith("| **"))
    .map((l) => {
      const cols = l.split("|").map((c) => c.trim()).filter(Boolean);
      return {
        id: cols[0]?.replace(/\*\*/g, "") || "",
        route: cols[1]?.replace(/`/g, "") || "",
        expected: cols[2]?.replace(/`/g, "") || "",
        actual: cols[3]?.replace(/`/g, "") || "",
        status: cols[4]?.replace(/`/g, "") || "",
        details: cols[5] || "",
      };
    });

  const summaryLines = lines
    .filter(
      (l) =>
        !l.trim().startsWith("|") &&
        !l.trim().startsWith("```") &&
        !l.includes("Test Runner Execution")
    )
    .join("\n")
    .trim();

  const cliLogs = qaText.includes("```text")
    ? qaText.split("```text")[1]?.split("```")[0]?.trim()
    : "";

  return (
    <div className="p-3 rounded-xl bg-[#16181d] border border-white/[0.08] space-y-3 text-[12px]">
      <div className="flex items-center justify-between border-b border-white/[0.07] pb-2">
        <span className="font-medium text-zinc-200 flex items-center gap-1.5">
          <FlaskConical className="h-3.5 w-3.5 text-purple-400" /> Agent 4 QA Audit
        </span>
        <span className={`text-[10px] border px-2 py-0.5 rounded-full font-semibold ${badgeClass}`}>
          {badgeText}
        </span>
      </div>

      {summaryLines && (
        <div className="text-zinc-300 text-[11.5px] leading-relaxed whitespace-pre-wrap">
          {summaryLines}
        </div>
      )}

      {tableRows.length > 0 && (
        <div className="border border-white/[0.07] rounded-lg overflow-hidden">
          <div className="text-[10.5px] font-medium text-zinc-400 bg-white/[0.03] px-2.5 py-1.5 border-b border-white/[0.07]">
            Evaluated Black-Box Test Cases ({tableRows.length})
          </div>
          <div className="max-h-64 overflow-y-auto divide-y divide-white/[0.05] text-[11px]">
            {tableRows.map((r, i) => (
              <div key={i} className="p-2 hover:bg-white/[0.02] flex flex-col gap-1 transition">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-mono font-semibold text-zinc-200 shrink-0">{r.id}</span>
                    <span className="font-mono text-zinc-400 truncate">{r.route}</span>
                  </div>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0 ${
                      r.status === "PASSED"
                        ? "bg-emerald-500/15 text-emerald-400 border border-emerald-500/25"
                        : "bg-rose-500/15 text-rose-400 border border-rose-500/25"
                    }`}
                  >
                    {r.status} (HTTP {r.actual})
                  </span>
                </div>
                {r.details && (
                  <div className="text-zinc-500 text-[10.5px] pl-1">{r.details}</div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {cliLogs && (
        <div className="space-y-1">
          <div className="text-[10px] text-zinc-500 font-mono">Console Output:</div>
          <pre className="bg-[#0b0c0f] p-2.5 rounded-lg font-mono text-[10.5px] text-emerald-400 border border-white/[0.07] overflow-x-auto whitespace-pre-wrap leading-tight max-h-40">
            {cliLogs}
          </pre>
        </div>
      )}

      {tableRows.length === 0 && !cliLogs && (
        <pre className="font-sans text-zinc-300 whitespace-pre-wrap leading-relaxed text-[12px]">
          {latestQa.text}
        </pre>
      )}
    </div>
  );
};
