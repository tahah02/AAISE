"use client";

import React, { useState } from "react";
import { Check, RotateCcw } from "lucide-react";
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
  let placeholderText = "e.g., Update database schema or change API contract specifications...";
  if (gate.includes("DEV") || gate.includes("CODE")) {
    agentTitle = "Agent 3 (Main Coding Agent)";
    placeholderText = "e.g., Fix compiler errors, correct service methods, or adjust architecture...";
  } else if (gate.includes("QA")) {
    agentTitle = "Agent 4 (QA Engineer)";
    placeholderText = "e.g., Re-test specific route or revise contract assertion criteria...";
  } else if (gate.includes("SEC")) {
    agentTitle = "Agent 5 (Security Reviewer)";
    placeholderText = "e.g., Provide remediation advice for identified vulnerability...";
  }

  return (
    <div className="bg-[#181308] border-2 border-amber-600/60 rounded-xl p-4 shadow-lg shadow-amber-950/20">
      <div className="flex items-center gap-2.5 mb-1.5">
        <div className="h-6 w-6 rounded-full bg-amber-500/20 border border-amber-500/40 flex items-center justify-center text-amber-400 font-semibold text-xs">
          !
        </div>
        <span className="font-semibold text-amber-300 text-[13px]">Human Approval Required</span>
        <span className="text-[10px] text-amber-500/80 ml-auto">{message.timestamp}</span>
      </div>

      <p className="text-amber-100/90 text-[12.5px] mb-3 ml-8 whitespace-pre-wrap">
        {message.text || "Human approval required to proceed to the next phase. Shall I proceed?"}
      </p>

      {message.status === "REJECTED" ? (
        <div className="flex items-center gap-2 text-amber-400 text-[12px] font-medium ml-8">
          <RotateCcw className="h-4 w-4" /> Revisions requested. Resuming agent to revise...
        </div>
      ) : message.isApproved || message.status === "APPROVED" ? (
        <div className="flex items-center gap-2 text-emerald-400 text-[12px] font-medium ml-8">
          <Check className="h-4 w-4" /> Approved! Proceeding to next phase...
        </div>
      ) : (
        <div className="flex items-center gap-3 ml-8">
          <button
            onClick={() => onApprove(message.approvalId)}
            className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-[12px] flex items-center gap-1.5 shadow-md shadow-emerald-700/30 transition"
          >
            <Check className="h-3.5 w-3.5" /> Approve & Continue
          </button>

          <button
            onClick={() => setShowFeedback((prev) => !prev)}
            className="px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 font-medium text-[12px] flex items-center gap-1.5 transition"
          >
            <RotateCcw className="h-3.5 w-3.5 text-amber-400" /> Request Changes
          </button>
        </div>
      )}

      {showFeedback && (
        <div className="mt-3 ml-8 p-3 rounded-lg bg-[#0e121e] border border-amber-600/40 space-y-2 animate-in fade-in duration-150">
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
            className="w-full bg-[#080b12] border border-slate-700 rounded px-2.5 py-1.5 text-[12px] text-slate-200 focus:outline-none focus:border-amber-500"
          />

          <div className="flex items-center gap-2 justify-end">
            <button
              onClick={() => {
                setShowFeedback(false);
                setFeedbackInput("");
              }}
              className="px-2.5 py-1 text-[11px] text-slate-400 hover:text-slate-200"
            >
              Cancel
            </button>
            <button
              onClick={handleSubmitFeedback}
              className="px-3 py-1 bg-amber-600 hover:bg-amber-500 text-white rounded text-[11px] font-medium"
            >
              Submit Revisions
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
