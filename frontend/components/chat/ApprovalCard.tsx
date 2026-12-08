"use client";

import React, { useState } from "react";
import { Check, CheckCircle2, RotateCcw, AlertTriangle } from "lucide-react";
import { ChatMessage } from "./types";

interface ApprovalCardProps {
  message: ChatMessage;
  index: number;
  onApprove: (approvalId?: string) => void;
  onRequestChanges: (approvalId?: string, feedbackText?: string) => void;
}

export const ApprovalCard: React.FC<ApprovalCardProps> = ({
  message,
  onApprove,
  onRequestChanges,
}) => {
  const [showFeedback, setShowFeedback] = useState(false);
  const [feedbackInput, setFeedbackInput] = useState("");

  const handleSubmitFeedback = () => {
    onRequestChanges(message.approvalId, feedbackInput);
    setShowFeedback(false);
    setFeedbackInput("");
  };

  const gate = (message.gateType || "").toUpperCase();
  let agentTitle = "Agent 1 (Documentation Reviewer)";
  let gateLabel = "Specification Review";
  let placeholderText = "e.g., Update database schema or change API contract specifications...";
  if (gate.includes("MOCK")) {
    agentTitle = "Agent 2 (Mock Vendor API Developer)";
    gateLabel = "Mock Vendor API Verification";
    placeholderText = "e.g., Add another deterministic test account or adjust mock endpoint route...";
  } else if (gate.includes("DEV") || gate.includes("CODE")) {
    agentTitle = "Agent 3 (Main Coding Agent)";
    gateLabel = "Channel Application Implementation";
    placeholderText = "e.g., Fix compiler errors, correct service methods, or adjust architecture...";
  } else if (gate.includes("QA")) {
    agentTitle = "Agent 4 (QA Engineer)";
    gateLabel = "QA Contract Verification";
    placeholderText = "e.g., Re-test specific route or revise contract assertion criteria...";
  } else if (gate.includes("SEC")) {
    agentTitle = "Agent 5 (Security Reviewer)";
    gateLabel = "Security SAST Audit";
    placeholderText = "e.g., Provide remediation advice for identified vulnerability...";
  }

  const isApproved = Boolean(message.isApproved || message.status === "APPROVED");
  const isRejected = message.status === "REJECTED";

  if (isApproved) {
    return (
      <div className="bg-emerald-950/20 border border-emerald-500/30 rounded-xl px-4 py-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
          <div className="min-w-0">
            <span className="font-semibold text-emerald-300 text-[12px]">Gate Approved</span>
            <span className="text-slate-500 mx-1.5">&bull;</span>
            <span className="text-slate-300 text-[12px]">{gateLabel}</span>
          </div>
        </div>
        <span className="text-[10px] text-slate-500 shrink-0 font-mono">{message.timestamp}</span>
      </div>
    );
  }

  if (isRejected) {
    return (
      <div className="bg-amber-950/20 border border-amber-500/35 rounded-xl px-4 py-2.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <RotateCcw className="h-4 w-4 text-amber-400 shrink-0" />
          <div className="min-w-0">
            <span className="font-semibold text-amber-300 text-[12px]">Revisions Requested</span>
            <span className="text-slate-500 mx-1.5">&bull;</span>
            <span className="text-slate-300 text-[12px]">{agentTitle} resuming with feedback</span>
          </div>
        </div>
        <span className="text-[10px] text-slate-500 shrink-0 font-mono">{message.timestamp}</span>
      </div>
    );
  }

  return (
    <div className="bg-[#161209] border border-amber-500/50 rounded-xl p-4 shadow-lg shadow-amber-950/20">
      <div className="flex items-center gap-2.5 mb-1.5">
        <div className="h-6 w-6 rounded-lg bg-amber-500/15 border border-amber-500/40 flex items-center justify-center text-amber-400 shrink-0">
          <AlertTriangle className="h-3.5 w-3.5" />
        </div>
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-semibold text-amber-300 text-[12.5px]">Human Approval Required</span>
          <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/25 text-amber-300/90">
            {gateLabel}
          </span>
        </div>
        <span className="text-[10px] text-amber-500/70 ml-auto font-mono">{message.timestamp}</span>
      </div>

      <p className="text-slate-200 text-[12.5px] mb-3.5 ml-8 leading-relaxed whitespace-pre-wrap">
        {message.text || "Review the deliverables above before advancing to the next phase."}
      </p>

      <div className="flex items-center gap-2.5 ml-8">
        <button
          onClick={() => onApprove(message.approvalId)}
          className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-[12px] flex items-center gap-1.5 shadow-md shadow-emerald-950/40 transition cursor-pointer"
        >
          <Check className="h-3.5 w-3.5" /> Approve &amp; Continue
        </button>

        <button
          onClick={() => setShowFeedback((prev) => !prev)}
          className="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 font-medium text-[12px] flex items-center gap-1.5 transition cursor-pointer"
        >
          <RotateCcw className="h-3.5 w-3.5 text-amber-400" /> Request Changes
        </button>
      </div>

      {showFeedback && (
        <div className="mt-3 ml-8 p-3 rounded-lg bg-[#0d111c] border border-amber-500/35 space-y-2 animate-in fade-in duration-150">
          <span className="text-[11px] font-semibold text-amber-300">
            Specify required changes for {agentTitle}:
          </span>
          <input
            type="text"
            value={feedbackInput}
            onChange={(e) => setFeedbackInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                handleSubmitFeedback();
              }
            }}
            placeholder={placeholderText}
            className="w-full bg-[#080b12] border border-slate-700 rounded-md px-2.5 py-1.5 text-[12px] text-slate-200 focus:outline-none focus:border-amber-500"
          />

          <div className="flex items-center gap-2 justify-end">
            <button
              onClick={() => {
                setShowFeedback(false);
                setFeedbackInput("");
              }}
              className="px-2.5 py-1 text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer"
            >
              Cancel
            </button>
            <button
              onClick={handleSubmitFeedback}
              className="px-3 py-1 bg-amber-600 hover:bg-amber-500 text-white rounded-md text-[11px] font-medium cursor-pointer"
            >
              Submit Revisions
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
