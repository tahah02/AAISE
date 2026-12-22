import React from "react";
import { ShieldCheck } from "lucide-react";
import type { ChatMessage } from "@/components/chat/types";

interface SecurityReportTableProps {
  messages: ChatMessage[];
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
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-zinc-500 text-[11.5px]">
        <ShieldCheck className="h-7 w-7 text-zinc-600 mb-2" />
        No security scans recorded yet.<br />
        When Agent 5 runs SAST security auditing, results will appear here.
      </div>
    );
  }

  const latestSec = secMsgs[secMsgs.length - 1];
  const secText = latestSec.text || "";
  const secUpper = secText.toUpperCase();
  const isSecRunning =
    secUpper.includes("RUNNING") ||
    secUpper.includes("IN PROGRESS") ||
    secUpper.includes("SCANNING") ||
    secUpper.includes("AUDITING");
  const isSecSkipped = secUpper.includes("SKIPPED") || secText.includes("Not Scanned");
  const hasVulns =
    secUpper.includes("FAILED") ||
    secUpper.includes("CRITICAL") ||
    secUpper.includes("HIGH") ||
    secUpper.includes("VULNERABILITY") ||
    secUpper.includes("VULNERABILITIES DETECTED");
  const isExplicitlyClean =
    !isSecRunning &&
    !isSecSkipped &&
    !hasVulns &&
    (secUpper.includes("PASSED") || secUpper.includes("VERIFIED CLEAN") || secUpper.includes("0 VULNERABILIT") || secUpper.includes("0 FINDINGS"));

  const secBadgeClass = isSecRunning
    ? "text-amber-300 bg-amber-500/10 border-amber-500/25"
    : isSecSkipped
    ? "text-zinc-400 bg-white/[0.04] border-white/[0.08]"
    : hasVulns
    ? "text-rose-400 bg-rose-500/10 border-rose-500/25"
    : isExplicitlyClean
    ? "text-emerald-400 bg-emerald-500/10 border-emerald-500/25"
    : "text-zinc-400 bg-white/[0.04] border-white/[0.08]";
  const secBadgeText = isSecRunning
    ? "RUNNING"
    : isSecSkipped
    ? "SKIPPED"
    : hasVulns
    ? "VULNERABILITIES DETECTED"
    : isExplicitlyClean
    ? "VERIFIED CLEAN"
    : "PENDING";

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
    <div className="p-3 rounded-xl bg-[#16181d] border border-white/[0.08] space-y-3 text-[12px]">
      <div className="flex items-center justify-between border-b border-white/[0.07] pb-2">
        <span className="font-medium text-zinc-200 flex items-center gap-1.5">
          <ShieldCheck className="h-3.5 w-3.5 text-amber-400" /> Agent 5 SAST Audit
        </span>
        <span className={`text-[10px] border px-2 py-0.5 rounded-full font-semibold ${secBadgeClass}`}>
          {secBadgeText}
        </span>
      </div>

      {secEvidenceRows.length > 0 && (
        <div className="border border-white/[0.07] rounded-lg overflow-hidden">
          <div className="text-[10.5px] font-medium text-zinc-400 bg-white/[0.03] px-2.5 py-1.5 border-b border-white/[0.07] flex items-center justify-between">
            <span>AST / Code Audit Evidence</span>
            <span className="text-zinc-500 font-mono text-[10px]">
              {secEvidenceRows.length} Checkpoints
            </span>
          </div>
          <div className="max-h-72 overflow-y-auto divide-y divide-white/[0.05] text-[11px]">
            {secEvidenceRows.map((r, i) => (
              <div key={i} className="p-2.5 hover:bg-white/[0.02] flex flex-col gap-1.5 transition">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-medium text-zinc-200 font-mono text-[11px]">{r.check}</span>
                    <span className="font-mono text-zinc-400 text-[10.5px] bg-white/[0.04] px-1.5 py-0.5 rounded border border-white/[0.07] truncate">
                      {r.file}
                    </span>
                  </div>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0 ${
                      r.status === "PASSED"
                        ? "bg-emerald-500/15 text-emerald-400 border border-emerald-500/25"
                        : "bg-rose-500/15 text-rose-400 border border-rose-500/25"
                    }`}
                  >
                    {r.status}
                  </span>
                </div>
                {r.snippet && (
                  <div className="bg-[#0b0c0f] p-1.5 rounded border border-white/[0.06] font-mono text-[10px] text-zinc-300 overflow-x-auto">
                    <span className="text-zinc-600 select-none mr-1.5">scanned:</span>
                    <code>{r.snippet}</code>
                  </div>
                )}
                {r.assertion && (
                  <div className="text-zinc-400 text-[10.5px] leading-snug">
                    <span className="text-zinc-600 mr-1 font-mono">assertion:</span>
                    {r.assertion}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <pre className="font-sans text-zinc-300 whitespace-pre-wrap leading-relaxed text-[11.5px] bg-[#0b0c0f] p-2.5 rounded-lg border border-white/[0.07]">
        {secText}
      </pre>
    </div>
  );
};
