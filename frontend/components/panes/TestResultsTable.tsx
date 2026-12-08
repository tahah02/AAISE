import React from "react";
import { FlaskConical, Activity } from "lucide-react";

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
  messages: Array<{ sender: string; text?: string; [key: string]: any }>;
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
          <div className="p-3 rounded-xl bg-[#101422] border border-purple-500/40 space-y-2">
            <div className="flex items-center justify-between border-b border-slate-800 pb-2">
              <span className="font-semibold text-purple-400 flex items-center gap-1.5 text-xs">
                <FlaskConical className="h-4 w-4" /> Agent 4 QA Contract Run (SQLite)
              </span>
              <span
                className={`text-[10px] border px-2 py-0.5 rounded-full font-bold ${
                  isFailed
                    ? "text-rose-400 bg-rose-950/60 border-rose-500/30"
                    : "text-emerald-400 bg-emerald-950/60 border-emerald-500/30"
                }`}
              >
                {latestRun.status}
              </span>
            </div>
            <div className="text-[11px] text-slate-400 flex items-center justify-between">
              <span>
                Type: <strong className="text-slate-200">{latestRun.execution_type}</strong>
              </span>
              <span>
                {latestRun.passed_count} Passed / {latestRun.failed_count} Failed
              </span>
            </div>
            <div className="space-y-1.5 pt-1 max-h-60 overflow-y-auto">
              {latestRun.results.map((res, idx) => (
                <div
                  key={res.id || idx}
                  className="p-2 rounded bg-slate-900 border border-slate-800 text-[11px] font-mono flex items-center justify-between"
                >
                  <div className="flex items-center gap-1.5 truncate max-w-[200px]">
                    <span className="text-cyan-400 font-bold">{res.test_key}</span>
                    <span className="text-slate-400">[{res.http_method}]</span>
                    <span className="text-slate-300 truncate">{res.endpoint}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className={res.status === "PASSED" ? "text-emerald-400" : "text-rose-400 font-bold"}>
                      {res.actual_status_code}
                    </span>
                    <span
                      className={`text-[9px] px-1 rounded ${
                        res.status === "PASSED"
                          ? "bg-emerald-950 text-emerald-400"
                          : "bg-rose-950 text-rose-400"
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
              className="w-full mt-2 py-1.5 px-3 rounded bg-purple-500/10 hover:bg-purple-500/20 border border-purple-500/30 text-purple-300 text-[11px] font-semibold flex items-center justify-center gap-1.5 transition"
            >
              <Activity className="h-3 w-3" />
              View All Historical QA Reports in Portal ↗
            </button>
          </div>
        </div>
      );
    }

    return (
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-slate-500 text-[11.5px]">
        <FlaskConical className="h-8 w-8 text-slate-600 mb-2" />
        No QA test results recorded yet.<br />
        When Agent 4 runs black-box contract testing, results will appear here.
      </div>
    );
  }

  const latestQa = qaMsgs[qaMsgs.length - 1];
  const qaText = latestQa.text || "";
  const isFailed = qaText.includes("FAILED");
  const isSkipped = qaText.includes("SKIPPED");

  const badgeClass = isSkipped
    ? "text-slate-400 bg-slate-900 border-slate-700"
    : isFailed
    ? "text-rose-400 bg-rose-950/60 border-rose-500/30"
    : "text-emerald-400 bg-emerald-950/60 border-emerald-500/30";
  const badgeText = isSkipped ? "SKIPPED" : isFailed ? "FAILED" : "PASSED";
  const borderClass = isFailed ? "border-rose-500/40" : "border-purple-500/40";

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
    <div className={`p-3 rounded-xl bg-[#101422] border ${borderClass} space-y-3 text-[12px]`}>
      <div className="flex items-center justify-between border-b border-slate-800 pb-2">
        <span className="font-semibold text-purple-400 flex items-center gap-1.5">
          <FlaskConical className="h-4 w-4" /> Agent 4: Independent QA Test Audit
        </span>
        <span className={`text-[10px] border px-2 py-0.5 rounded-full ${badgeClass}`}>
          {badgeText}
        </span>
      </div>

      {summaryLines && (
        <div className="text-slate-300 text-[11.5px] leading-relaxed whitespace-pre-wrap">
          {summaryLines}
        </div>
      )}

      {tableRows.length > 0 && (
        <div className="border border-slate-800 rounded-lg overflow-hidden">
          <div className="text-[10.5px] font-semibold text-slate-400 bg-slate-900/80 px-2.5 py-1.5 border-b border-slate-800">
            Evaluated Black-Box Test Cases ({tableRows.length} Tests)
          </div>
          <div className="max-h-64 overflow-y-auto divide-y divide-slate-800/60 text-[11px]">
            {tableRows.map((r, i) => (
              <div key={i} className="p-2 hover:bg-slate-850/40 flex flex-col gap-1 transition">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold text-cyan-400">{r.id}</span>
                    <span className="font-mono text-slate-300">{r.route}</span>
                  </div>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                      r.status === "PASSED"
                        ? "bg-emerald-950 text-emerald-400 border border-emerald-500/30"
                        : "bg-rose-950 text-rose-400 border border-rose-500/30"
                    }`}
                  >
                    {r.status} (HTTP {r.actual})
                  </span>
                </div>
                {r.details && (
                  <div className="text-slate-400 text-[10.5px] pl-1">
                    {r.details}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {cliLogs && (
        <div className="space-y-1">
          <div className="text-[10px] text-slate-400 font-mono">Console Test Output:</div>
          <pre className="bg-[#080b12] p-2 rounded-lg font-mono text-[10.5px] text-emerald-400 border border-slate-800 overflow-x-auto whitespace-pre-wrap leading-tight max-h-40">
            {cliLogs}
          </pre>
        </div>
      )}

      {tableRows.length === 0 && !cliLogs && (
        <pre className="font-sans text-slate-200 whitespace-pre-wrap leading-relaxed text-[12px]">
          {latestQa.text}
        </pre>
      )}
    </div>
  );
};
