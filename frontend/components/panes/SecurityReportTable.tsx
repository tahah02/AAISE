import React from "react";
import { ShieldCheck } from "lucide-react";

interface SecurityReportTableProps {
  messages: Array<{ sender: string; text?: string; [key: string]: any }>;
}

export const SecurityReportTable: React.FC<SecurityReportTableProps> = ({
  messages,
}) => {
  const secMsgs = messages.filter(
    (m) =>
      !m.isApprovalCard &&
      !m.approvalRequired &&
      !(m.text || "").startsWith("Human approval required") &&
      (m.sender === "agent5" || (m.text && m.text.includes("Security SAST Audit Report")))
  );

  if (secMsgs.length === 0) {
    return (
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-slate-500 text-[11.5px]">
        <ShieldCheck className="h-8 w-8 text-slate-600 mb-2" />
        No security scans recorded yet.<br />
        When Agent 5 runs SAST security auditing, results will appear here.
      </div>
    );
  }

  const latestSec = secMsgs[secMsgs.length - 1];
  const secText = latestSec.text || "";
  const hasVulns =
    secText.includes("CRITICAL") || secText.includes("HIGH") || secText.includes("VULNERABILITY");
  const isSecSkipped = secText.includes("SKIPPED") || secText.includes("Not Scanned");

  const secBadgeClass = isSecSkipped
    ? "text-slate-400 bg-slate-900 border-slate-700"
    : hasVulns
    ? "text-rose-400 bg-rose-950/60 border-rose-500/30"
    : "text-emerald-400 bg-emerald-950/60 border-emerald-500/30";
  const secBadgeText = isSecSkipped
    ? "SKIPPED"
    : hasVulns
    ? "VULNERABILITIES DETECTED"
    : "VERIFIED CLEAN";
  const secBorderClass = hasVulns ? "border-rose-500/40" : "border-amber-500/40";

  const secLines = secText.split("\n");
  const secEvidenceRows = secLines
    .filter((l) => l.trim().startsWith("| **"))
    .map((l) => {
      const cols = l.split("|").map((c) => c.trim()).filter(Boolean);
      return {
        check: cols[0]?.replace(/\*\*/g, "") || "",
        file: cols[1]?.replace(/`/g, "") || "",
        status: cols[2]?.replace(/`/g, "") || "",
        snippet: cols[3]?.replace(/`/g, "") || "",
        assertion: cols[4] || "",
      };
    });

  return (
    <div className={`p-3 rounded-xl bg-[#101422] border ${secBorderClass} space-y-3 text-[12px]`}>
      <div className="flex items-center justify-between border-b border-slate-800 pb-2">
        <span className="font-semibold text-amber-400 flex items-center gap-1.5">
          <ShieldCheck className="h-4 w-4" /> Agent 5: Security SAST Audit Report
        </span>
        <span className={`text-[10px] border px-2 py-0.5 rounded-full ${secBadgeClass}`}>
          {secBadgeText}
        </span>
      </div>

      {secEvidenceRows.length > 0 && (
        <div className="border border-slate-800 rounded-lg overflow-hidden">
          <div className="text-[10.5px] font-semibold text-slate-300 bg-slate-900/90 px-2.5 py-1.5 border-b border-slate-800 flex items-center justify-between">
            <span>Verifiable AST / Code Audit Evidence</span>
            <span className="text-amber-400 font-mono text-[10px]">
              {secEvidenceRows.length} Checkpoints Inspected
            </span>
          </div>
          <div className="max-h-72 overflow-y-auto divide-y divide-slate-800/60 text-[11px]">
            {secEvidenceRows.map((r, i) => (
              <div key={i} className="p-2.5 hover:bg-slate-850/40 flex flex-col gap-1.5 transition">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-amber-300 font-mono text-[11px]">{r.check}</span>
                    <span className="font-mono text-cyan-400 text-[10.5px] bg-cyan-950/50 px-1.5 py-0.5 rounded border border-cyan-500/20">
                      {r.file}
                    </span>
                  </div>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                      r.status === "PASSED"
                        ? "bg-emerald-950 text-emerald-400 border border-emerald-500/30"
                        : "bg-rose-950 text-rose-400 border border-rose-500/30"
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
                {r.snippet && (
                  <div className="bg-[#080b12] p-1.5 rounded border border-slate-800/80 font-mono text-[10px] text-slate-300 overflow-x-auto">
                    <span className="text-slate-500 select-none mr-1.5">scanned:</span>
                    <code>{r.snippet}</code>
                  </div>
                )}
                {r.assertion && (
                  <div className="text-slate-400 text-[10.5px] leading-snug">
                    <span className="text-slate-500 mr-1 font-mono">assertion:</span>
                    {r.assertion}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <pre className="font-sans text-slate-200 whitespace-pre-wrap leading-relaxed text-[11.5px] bg-black/30 p-2.5 rounded-lg border border-slate-800/80">
        {secText}
      </pre>
    </div>
  );
};
