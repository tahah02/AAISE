"use client";

import React, { useState, useRef, useEffect } from "react";
import {
  Bot,
  FileCode2,
  FlaskConical,
  ShieldCheck,
  Code2,
  FileText,
  ChevronDown,
  ChevronUp,
  Paperclip,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Terminal,
  Check,
  Copy,
  Zap,
  Clock,
  GitBranch,
  Play,
  Loader2,
  Square,
  X,
  AtSign,
  Send,
} from "lucide-react";
import { ChatMessage } from "./types";
import { FormattedMessageText } from "./FormattedMessageText";
import { ApprovalCard } from "./ApprovalCard";
import { ClarificationCard } from "./ClarificationCard";
import { EditableDecisionsTable, extractEditableDecisionTable } from "./EditableDecisionsTable";

interface ChatPanelProps {
  messages: ChatMessage[];
  streamStatus: string;
  isSubmitting: boolean;
  isWorkflowRunning: boolean;
  isCancelling: boolean;
  inputMessage: string;
  setInputMessage: React.Dispatch<React.SetStateAction<string>>;
  attachedFiles: File[];
  setAttachedFiles: React.Dispatch<React.SetStateAction<File[]>>;
  agentToggles: {
    agent2: boolean;
    agent4: boolean;
    agent5: boolean;
  };
  currentActiveAgent: { id: string; name: string; color: string };
  setSelectedAgent: (ag: { id: string; name: string; color: string }) => void;
  gitPushUrl: string;
  setGitPushUrl: React.Dispatch<React.SetStateAction<string>>;
  isPushingGit: boolean;
  mockGitPushUrl: string;
  setMockGitPushUrl: React.Dispatch<React.SetStateAction<string>>;
  isPushingMockGit: boolean;
  hasMockRepo: boolean;
  hasTddOrArtifacts?: boolean;
  onSendMessage: (e?: React.FormEvent) => void;
  onCancelWorkflow: () => void;
  onClearMessages: () => void;
  onApprove: (approvalId?: string) => void;
  onRequestChanges: (approvalId?: string, feedbackText?: string) => void;
  onQuickGitPush: (explicitUrl?: string, targetRepo?: "channel" | "mock") => void;
  onSubmitClarification?: (answerText: string) => void;
}

export const ChatPanel: React.FC<ChatPanelProps> = ({
  messages,
  streamStatus,
  isSubmitting,
  isWorkflowRunning,
  isCancelling,
  inputMessage,
  setInputMessage,
  attachedFiles,
  setAttachedFiles,
  currentActiveAgent,
  setSelectedAgent,
  gitPushUrl,
  setGitPushUrl,
  isPushingGit,
  mockGitPushUrl,
  setMockGitPushUrl,
  isPushingMockGit,
  hasMockRepo,
  hasTddOrArtifacts = false,
  onSendMessage,
  onCancelWorkflow,
  onClearMessages,
  onApprove,
  onRequestChanges,
  onQuickGitPush,
  onSubmitClarification,
}) => {
  const [expandedDocMessages, setExpandedDocMessages] = useState<Record<string, boolean>>({});
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const chatInputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const soloAgentMeta: Record<string, { id: string; name: string; color: string; pillCls: string }> = {
    agent1: { id: "agent1", name: "Agent 1: Doc Reviewer", color: "text-emerald-400", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
    agent2: { id: "agent2", name: "Agent 2: Mock Vendor", color: "text-cyan-400", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
    agent3: { id: "agent3", name: "Agent 3: Main Coder", color: "text-blue-400", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
    agent4: { id: "agent4", name: "Agent 4: QA Engineer", color: "text-purple-400", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
    agent5: { id: "agent5", name: "Agent 5: Security Reviewer", color: "text-amber-400", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
    auto: { id: "auto", name: "Auto (All Agents)", color: "text-zinc-200", pillCls: "border-white/[0.1] bg-white/[0.04] text-zinc-200 hover:bg-white/[0.08]" },
  };

  const toggleDocExpanded = (msgId: string) => {
    setExpandedDocMessages((prev) => ({
      ...prev,
      [msgId]: !prev[msgId],
    }));
  };

  const isActive = isSubmitting || isWorkflowRunning || streamStatus === "streaming" || streamStatus === "running";

  return (
    <div className="flex-1 flex flex-col min-w-0 bg-[#0d0e11]">
      <div className="h-10 shrink-0 border-b border-white/[0.07] px-4 flex items-center justify-between">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-medium text-zinc-200 text-[12.5px]">Conversation</span>

          {streamStatus !== "idle" && (
            <span className="flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] bg-white/[0.05] border border-white/[0.09] text-zinc-300">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
              {streamStatus}
            </span>
          )}

          {(isActive || isCancelling) && (
            <button
              onClick={onCancelWorkflow}
              disabled={isCancelling}
              className="flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[10.5px] bg-rose-500/15 border border-rose-500/35 text-rose-300 hover:bg-rose-500/25 transition font-medium cursor-pointer disabled:opacity-50"
              title="Cancel active execution"
            >
              {isCancelling ? (
                <>
                  <Loader2 className="h-2.5 w-2.5 animate-spin text-rose-300" />
                  <span>Stopping...</span>
                </>
              ) : (
                <>
                  <Square className="h-2.5 w-2.5 fill-rose-300" />
                  <span>Stop</span>
                </>
              )}
            </button>
          )}
        </div>

        {messages.length > 0 && (
          <button
            onClick={onClearMessages}
            className="text-[11px] text-zinc-500 hover:text-zinc-200 px-2 py-0.5 rounded hover:bg-white/[0.05] transition cursor-pointer"
          >
            Clear
          </button>
        )}
      </div>

      {messages.length > 0 && (
        <div className="flex-1 overflow-y-auto px-5 py-5">
          <div className="max-w-3xl mx-auto space-y-5">
            {messages.map((m, i) => (
              <div key={m.id || `msg-${i}`} className="flex items-start gap-3">
                {m.sender === "user" ? (
                  <div className="h-6 w-6 rounded-md bg-white/[0.09] border border-white/[0.1] flex items-center justify-center text-[10px] font-semibold text-zinc-200 shrink-0 mt-1">
                    TH
                  </div>
                ) : m.sender === "assistant" ? (
                  <div className="h-6 w-6 rounded-md bg-white/[0.04] border border-white/[0.09] flex items-center justify-center text-zinc-300 shrink-0 mt-1">
                    <Bot className="h-3.5 w-3.5" />
                  </div>
                ) : m.sender === "agent1" ? (
                  <div className="h-6 w-6 rounded-md bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center text-emerald-400 shrink-0 mt-1">
                    <FileCode2 className="h-3.5 w-3.5" />
                  </div>
                ) : m.sender === "agent4" ? (
                  <div className="h-6 w-6 rounded-md bg-purple-500/10 border border-purple-500/25 flex items-center justify-center text-purple-400 shrink-0 mt-1">
                    <FlaskConical className="h-3.5 w-3.5" />
                  </div>
                ) : m.sender === "agent5" ? (
                  <div className="h-6 w-6 rounded-md bg-amber-500/10 border border-amber-500/25 flex items-center justify-center text-amber-400 shrink-0 mt-1">
                    <ShieldCheck className="h-3.5 w-3.5" />
                  </div>
                ) : (
                  <div className="h-6 w-6 rounded-md bg-sky-500/10 border border-sky-500/25 flex items-center justify-center text-sky-400 shrink-0 mt-1">
                    <Code2 className="h-3.5 w-3.5" />
                  </div>
                )}

                <div className="flex-1 min-w-0 space-y-3">
                  {!(m.approvalRequired || m.isApprovalCard) && (
                    <div
                      className={
                        m.sender === "user"
                          ? "bg-[#16181d] border border-white/[0.07] rounded-xl px-4 py-3"
                          : "bg-[#121317] border border-white/[0.06] rounded-xl px-4 py-3.5"
                      }
                    >
                      <div className="flex items-center justify-between mb-1.5">
                        <span
                          className={`font-medium text-[12px] ${
                            m.sender === "user"
                              ? "text-zinc-200"
                              : m.sender === "assistant"
                              ? "text-zinc-200"
                              : m.sender === "agent1"
                              ? "text-emerald-400"
                              : m.sender === "agent4"
                              ? "text-purple-400"
                              : m.sender === "agent5"
                              ? "text-amber-400"
                              : "text-sky-400"
                          }`}
                        >
                          {m.senderName}
                        </span>
                        <span className="text-[10px] text-zinc-600 font-mono">{m.timestamp}</span>
                      </div>

                      {m.text && (() => {
                        const markerIdx = m.text.indexOf("## Attached Specifications:");
                        const hasAttachedDoc = markerIdx !== -1;
                        let promptPart = hasAttachedDoc ? m.text.slice(0, markerIdx).trim() : m.text;
                        const docPart = hasAttachedDoc ? m.text.slice(markerIdx).trim() : "";
                        const docNameMatch = docPart ? docPart.match(/### Document:\s*([^\n\r]+)/) : null;
                        const docName = docNameMatch ? docNameMatch[1].trim() : (m.attachedFiles?.[0]?.name || "Attached Requirements Specification");
                        const isExpanded = Boolean(expandedDocMessages[m.id]);

                        const hasInteractiveQaTable = Boolean(m.qaReport?.testResults && m.qaReport.testResults.length > 0);
                        if (hasInteractiveQaTable && promptPart) {
                          const cutIdx = promptPart.search(/\n####\s+(Isolated Unit Tests|Integration Tests)|\nTest Runner Execution:/i);
                          if (cutIdx > 0) {
                            promptPart = promptPart.slice(0, cutIdx).trim();
                          }
                        }

                        const isClarificationCard =
                          m.sender === "assistant" &&
                          typeof m.text === "string" &&
                          (m.text.includes("Tech Stack Selection Required") ||
                            m.text.includes("Requirement Discovery & Clarification"));

                        if (isClarificationCard && onSubmitClarification) {
                          const msgIndex = messages.findIndex((item) => item.id === m.id);
                          const hasSubsequentUserReply =
                            msgIndex >= 0 &&
                            messages.slice(msgIndex + 1).some((later) => later.sender === "user");
                          return (
                            <ClarificationCard
                              messageText={m.text}
                              isAnswered={hasSubsequentUserReply}
                              isSubmitting={isSubmitting}
                              onSubmit={onSubmitClarification}
                            />
                          );
                        }

                        const parsedDecisionTable =
                          m.sender !== "user" && typeof m.text === "string"
                            ? extractEditableDecisionTable(m.text)
                            : null;

                        if (parsedDecisionTable && onSubmitClarification) {
                          const msgIndex = messages.findIndex((item) => item.id === m.id);
                          const hasSubsequentUserReply =
                            msgIndex >= 0 &&
                            messages.slice(msgIndex + 1).some((later) => later.sender === "user");
                          return (
                            <EditableDecisionsTable
                              parsed={parsedDecisionTable}
                              isAnswered={hasSubsequentUserReply}
                              isSubmitting={isSubmitting}
                              onSubmit={onSubmitClarification}
                            />
                          );
                        }

                        return (
                          <div className="space-y-3">
                            {promptPart && <FormattedMessageText text={promptPart} />}

                            {(hasAttachedDoc || (m.attachedFiles && m.attachedFiles.length > 0)) && (
                              <div className="rounded-lg border border-white/[0.08] bg-[#0e0f13] p-3 transition-all">
                                <div className="flex items-center justify-between gap-3">
                                  <div className="flex items-center gap-3 min-w-0">
                                    <div className="h-8 w-8 rounded-lg bg-white/[0.05] border border-white/[0.08] flex items-center justify-center text-zinc-300 shrink-0">
                                      <FileText className="h-4 w-4" />
                                    </div>
                                    <div className="min-w-0">
                                      <div className="font-medium text-zinc-100 text-[12.5px] truncate max-w-[280px] sm:max-w-md">
                                        {docName}
                                      </div>
                                      <div className="text-[10.5px] text-zinc-500 flex items-center gap-2 mt-0.5">
                                        <span className="inline-flex items-center gap-1 text-emerald-400 font-medium">
                                          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                                          Document Ingested
                                        </span>
                                        {docPart && (
                                          <>
                                            <span>&bull;</span>
                                            <span className="text-zinc-400 font-mono">
                                              {docPart.length.toLocaleString()} chars
                                            </span>
                                          </>
                                        )}
                                      </div>
                                    </div>
                                  </div>

                                  {docPart && (
                                    <button
                                      type="button"
                                      onClick={() => toggleDocExpanded(m.id)}
                                      className="flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-medium bg-white/[0.05] hover:bg-white/[0.09] text-zinc-200 border border-white/[0.08] transition shrink-0 cursor-pointer"
                                      title={isExpanded ? "Collapse document text" : "Expand extracted text"}
                                    >
                                      {isExpanded ? (
                                        <>
                                          <ChevronUp className="h-3.5 w-3.5 text-zinc-400" />
                                          <span>Hide</span>
                                        </>
                                      ) : (
                                        <>
                                          <ChevronDown className="h-3.5 w-3.5 text-zinc-400" />
                                          <span>Preview</span>
                                        </>
                                      )}
                                    </button>
                                  )}
                                </div>

                                {isExpanded && docPart && (
                                  <div className="mt-3 pt-2.5 border-t border-white/[0.07]">
                                    <div className="max-h-80 overflow-y-auto pr-2 bg-[#0a0b0e] p-3 rounded-lg border border-white/[0.07] text-zinc-300 text-[11.5px] font-mono leading-relaxed whitespace-pre-wrap select-text">
                                      {docPart}
                                    </div>
                                  </div>
                                )}
                              </div>
                            )}

                            {!hasAttachedDoc && !m.attachedFiles?.length && hasInteractiveQaTable && m.text.length > promptPart.length + 100 && (
                              <div className="space-y-2">
                                <div className="flex items-center justify-between text-[11px] text-zinc-300 font-medium bg-white/[0.03] px-3 py-1.5 rounded-lg border border-white/[0.07]">
                                  <span className="flex items-center gap-1.5">
                                    <Terminal className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                                    <span>Raw Test Runner Logs</span>
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => toggleDocExpanded(m.id)}
                                    className="text-[10.5px] text-zinc-400 hover:text-zinc-100 font-medium cursor-pointer"
                                  >
                                    {isExpanded ? "Hide" : "View Logs"}
                                  </button>
                                </div>
                                {isExpanded && (
                                  <div className="max-h-96 overflow-y-auto pr-2 bg-[#0a0b0e] p-3 rounded-lg border border-white/[0.07] text-zinc-300 text-[11.5px] font-mono leading-relaxed whitespace-pre-wrap break-words select-text">
                                    {m.text}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })()}

                      {m.checklist && (
                        <div className="mt-3 space-y-1.5 text-[11.5px] text-zinc-300">
                          {m.checklist.map((item, idx) => {
                            const itemLower = item.toLowerCase();
                            const isZeroErrors = itemLower.includes("0 error") || itemLower.includes("0 errors") || itemLower.includes("0 failed");
                            const isRepaired = itemLower.includes("repaired") || itemLower.includes("remed");
                            const isFailure = !isZeroErrors && (itemLower.includes("failed") || (itemLower.includes("error") && !isRepaired));
                            const isWarning = itemLower.includes("warning");
                            return (
                              <div
                                key={idx}
                                className={`flex items-start gap-2 ${
                                  isFailure
                                    ? "text-rose-400 font-medium"
                                    : isWarning
                                    ? "text-amber-300 font-medium"
                                    : "text-emerald-400"
                                }`}
                              >
                                {isFailure ? (
                                  <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-500 mt-0.5" />
                                ) : isWarning ? (
                                  <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-400 mt-0.5" />
                                ) : (
                                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400 mt-0.5" />
                                )}
                                <span>{item}</span>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {m.buildInfo && (
                        <div
                          className={`mt-3 rounded-lg border p-3.5 text-[12px] ${
                            m.buildInfo.buildSuccess
                              ? m.buildInfo.wasRepaired
                                ? "bg-[#151410] border-amber-500/30 text-amber-200"
                                : "bg-[#101613] border-emerald-500/25 text-emerald-200"
                              : "bg-[#181011] border-rose-500/35 text-rose-200"
                          }`}
                        >
                          <div className="flex items-center justify-between font-mono text-[11px] mb-2 border-b pb-1.5 border-white/[0.07]">
                            <span className="font-medium flex items-center gap-1.5 text-zinc-300">
                              <Terminal className="h-3.5 w-3.5 text-zinc-400" />
                              Build Diagnostics &bull; {m.buildInfo.framework || "Compiler"}
                            </span>
                            <span className="px-2 py-0.5 rounded font-semibold text-[10px] tracking-wide uppercase">
                              {m.buildInfo.buildSuccess
                                ? m.buildInfo.wasRepaired
                                  ? `Auto-Repaired (Attempt ${m.buildInfo.attempts || 2})`
                                  : "Build Verified (0 Errors)"
                                : `Build Failed (Attempt ${m.buildInfo.attempts || 1})`}
                            </span>
                          </div>
                          {m.buildInfo.errorSummary ? (
                            <div className="bg-[#0a0b0e] rounded-md p-2.5 text-rose-300 font-mono text-[11px] whitespace-pre-wrap overflow-x-auto max-h-48 border border-rose-500/20 select-text leading-relaxed">
                              {m.buildInfo.errorSummary}
                            </div>
                          ) : m.buildInfo.buildSuccess ? (
                            <div className="text-[11.5px] text-emerald-300/80 font-mono flex items-center gap-1.5">
                              <Check className="h-3 w-3 text-emerald-400" />
                              Compilation succeeded with exit code 0. Zero compiler errors detected.
                            </div>
                          ) : (
                            <div className="text-[11.5px] text-rose-300/80 font-mono">
                              Build or unit test verification failed. Review diagnostics above.
                            </div>
                          )}
                        </div>
                      )}

                      {m.qaReport && (
                        <div
                          className={`mt-3 rounded-lg border p-3.5 text-[12px] ${
                            m.qaReport.status === "PASSED"
                              ? "bg-[#101513] border-emerald-500/25 text-emerald-100"
                              : "bg-[#171011] border-rose-500/35 text-rose-100"
                          }`}
                        >
                          <div className="flex items-center justify-between mb-3 border-b pb-2 border-white/[0.07] font-mono text-[11px]">
                            <div className="flex items-center gap-2">
                              <FlaskConical className={`h-4 w-4 ${m.qaReport.status === "PASSED" ? "text-emerald-400" : "text-rose-400"}`} />
                              <span className="font-medium text-zinc-200">
                                {m.qaReport.liveExecuted ? "Live HTTP Contract Test Report" : "Contract Specification Test Report"}
                              </span>
                            </div>
                            <div className="flex items-center gap-1.5 text-[10px]">
                              <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 font-semibold">
                                {m.qaReport.passedCount} Passed
                              </span>
                              {m.qaReport.failedCount > 0 && (
                                <span className="px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/25 font-semibold">
                                  {m.qaReport.failedCount} Failed
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="overflow-x-auto rounded-lg border border-white/[0.07] bg-[#0b0c0f]">
                            <table className="w-full text-left font-mono text-[11px]">
                              <thead>
                                <tr className="border-b border-white/[0.07] bg-white/[0.03] text-zinc-400 text-[10px] uppercase tracking-wider">
                                  <th className="py-2 px-2.5">Status</th>
                                  <th className="py-2 px-2">Type</th>
                                  <th className="py-2 px-2.5">Target / Scenario</th>
                                  <th className="py-2 px-2">Expected</th>
                                  <th className="py-2 px-2">Actual</th>
                                  <th className="py-2 px-2">Latency</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-white/[0.05]">
                                {m.qaReport.testResults.map((tr, idx) => {
                                  const isPass = tr.status === "PASSED";
                                  const isIntegrationTest = tr.category === "INTEGRATION_TEST" || tr.testKey?.startsWith("IT") || tr.name?.startsWith("IT");
                                  const isUnitTest = !isIntegrationTest && (tr.category === "UNIT_TEST" || tr.testKey?.startsWith("UT") || tr.name?.startsWith("UT") || !tr.httpMethod);
                                  const methodColor =
                                    isIntegrationTest ? "bg-sky-500/15 text-sky-300 border-sky-500/25" :
                                    isUnitTest ? "bg-purple-500/15 text-purple-300 border-purple-500/25" :
                                    tr.httpMethod === "POST" ? "bg-blue-500/15 text-blue-300 border-blue-500/25" :
                                    tr.httpMethod === "GET" ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/25" :
                                    tr.httpMethod === "DELETE" ? "bg-rose-500/15 text-rose-300 border-rose-500/25" :
                                    "bg-amber-500/15 text-amber-300 border-amber-500/25";
                                  const badgeLabel = isIntegrationTest ? "INTEG" : isUnitTest ? "UNIT" : tr.httpMethod;
                                  return (
                                    <React.Fragment key={idx}>
                                      <tr className="hover:bg-white/[0.02] transition-colors">
                                        <td className="py-2 px-2.5">
                                          {isPass ? (
                                            <span className="flex items-center gap-1 text-emerald-400 font-semibold text-[10.5px]">
                                              <CheckCircle2 className="h-3.5 w-3.5" />
                                              PASS
                                            </span>
                                          ) : (
                                            <span className="flex items-center gap-1 text-rose-400 font-semibold text-[10.5px]">
                                              <XCircle className="h-3.5 w-3.5" />
                                              FAIL
                                            </span>
                                          )}
                                        </td>
                                        <td className="py-2 px-2">
                                          <span className={`px-1.5 py-0.5 rounded text-[9.5px] font-semibold border ${methodColor}`}>
                                            {badgeLabel}
                                          </span>
                                        </td>
                                        <td className="py-2 px-2.5 font-mono text-zinc-200">
                                          {(isUnitTest || isIntegrationTest) ? (
                                            <span className="truncate max-w-[280px] inline-block" title={tr.name || tr.details}>
                                              {tr.testKey ? `${tr.testKey}: ${tr.name || tr.details || "Assertion"}` : (tr.name || "Assertion")}
                                            </span>
                                          ) : (
                                            <span>{tr.endpoint}</span>
                                          )}
                                        </td>
                                        <td className="py-2 px-2 text-zinc-400">{tr.expectedStatus}</td>
                                        <td className={`py-2 px-2 font-semibold ${isPass ? "text-emerald-400" : "text-rose-400"}`}>
                                          {tr.actualStatus}
                                        </td>
                                        <td className="py-2 px-2 text-zinc-500 text-[10px]">{tr.latency}</td>
                                      </tr>
                                      {tr.curlCommand && (
                                        <tr className="bg-[#08090c]">
                                          <td colSpan={6} className="py-1.5 px-3 border-t border-white/[0.05]">
                                            <div className="flex items-center justify-between text-[10px] text-zinc-500 mb-0.5">
                                              <span>Reproduction curl:</span>
                                              <button
                                                onClick={() => navigator.clipboard.writeText(tr.curlCommand || "")}
                                                className="hover:text-zinc-200 text-zinc-400 flex items-center gap-1 transition-colors cursor-pointer"
                                                title="Copy curl command"
                                              >
                                                <Copy className="h-2.5 w-2.5" /> Copy
                                              </button>
                                            </div>
                                            <code className="text-zinc-300 text-[10.5px] select-all break-all font-mono">
                                              {tr.curlCommand}
                                            </code>
                                          </td>
                                        </tr>
                                      )}
                                    </React.Fragment>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}

                      {m.workingTasks && (
                        <div className="mt-3 space-y-1.5 text-[11.5px] text-zinc-300">
                          {m.workingTasks.map((t, idx) => (
                            <div key={idx} className="flex items-center gap-2 text-zinc-300">
                              <span className="h-1.5 w-1.5 rounded-full bg-zinc-400 animate-pulse" />
                              <span>{t}</span>
                            </div>
                          ))}
                        </div>
                      )}

                      {m.telemetry && (
                        <div className="mt-3 pt-2.5 border-t border-white/[0.06] flex flex-wrap items-center gap-2 font-mono text-[10.5px]">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white/[0.04] text-zinc-300 border border-white/[0.07]">
                            <Zap className="h-3 w-3 text-amber-400" />
                            <span>{m.telemetry.totalTokens.toLocaleString()} tokens</span>
                          </span>
                          <span
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-white/[0.04] text-zinc-400 border border-white/[0.07]"
                            title={
                              m.telemetry.llmLatencySec && m.telemetry.taskDurationSec && m.telemetry.taskDurationSec > m.telemetry.llmLatencySec + 3
                                ? `Task Total Execution: ${m.telemetry.taskDurationLabel || m.telemetry.taskDurationSec + "s"} | LLM Inference: ${m.telemetry.llmLatencySec}s`
                                : `Execution Latency: ${m.telemetry.durationLabel || m.telemetry.latencySec + "s"}`
                            }
                          >
                            <Clock className="h-3 w-3 text-zinc-500" />
                            <span>
                              {m.telemetry.taskDurationLabel || m.telemetry.durationLabel || `${m.telemetry.latencySec}s`}
                              {m.telemetry.llmLatencySec && m.telemetry.taskDurationSec && m.telemetry.taskDurationSec > m.telemetry.llmLatencySec + 3
                                ? ` (LLM: ${m.telemetry.llmLatencySec}s)`
                                : ""}
                            </span>
                          </span>
                          <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-white/[0.04] text-emerald-400 border border-white/[0.07]">
                            {m.telemetry.costLabel}
                          </span>
                        </div>
                      )}

                      {(m.text?.includes("Would you like to push this release to GitHub") || (m as any).is_release_completed || (m as any).metadata?.is_release_completed) && (() => {
                        const showDualRepoInputs =
                          Boolean((m as any).has_mock_repo) ||
                          Boolean((m as any).metadata?.has_mock_repo) ||
                          Boolean(m.text?.includes("mock:")) ||
                          hasMockRepo;

                        return (
                          <div className="mt-3 p-3.5 rounded-xl bg-[#0e0f13] border border-white/[0.09] space-y-3">
                            <div className="flex items-center gap-2.5">
                              <div className="h-7 w-7 rounded-lg bg-white/[0.05] border border-white/[0.08] flex items-center justify-center text-zinc-300 shrink-0">
                                <GitBranch className="h-3.5 w-3.5" />
                              </div>
                              <div className="min-w-0">
                                <div className="text-[12px] font-medium text-zinc-100">Push Release to Remote Git</div>
                                <div className="text-[10.5px] text-zinc-500">
                                  {showDualRepoInputs
                                    ? <>Independent remote push for <code className="text-zinc-300">channel-app</code> &amp; <code className="text-zinc-300">mock-vendor-api</code> (<code className="text-zinc-400">develop</code>)</>
                                    : <>Upload verified branch <code className="text-zinc-300">develop</code> to GitHub / GitLab</>}
                                </div>
                              </div>
                            </div>

                            <div className="space-y-1">
                              {showDualRepoInputs && (
                                <div className="flex items-center justify-between text-[10.5px] px-0.5">
                                  <span className="font-medium text-zinc-300 flex items-center gap-1.5">
                                    <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
                                    Channel Application
                                    <code className="text-[10px] text-zinc-500 font-mono">(channel-app)</code>
                                  </span>
                                  <span className="text-[10px] text-zinc-600">Independent push</span>
                                </div>
                              )}
                              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                                <input
                                  type="text"
                                  value={gitPushUrl}
                                  onChange={(e) => setGitPushUrl(e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === "Enter" && gitPushUrl.trim() && !isPushingGit) {
                                      onQuickGitPush(undefined, "channel");
                                    }
                                  }}
                                  placeholder={
                                    showDualRepoInputs
                                      ? "https://github.com/username/channel-app.git"
                                      : "https://github.com/username/repository.git"
                                  }
                                  className="flex-1 bg-[#141519] border border-white/[0.1] rounded-lg px-3 py-1.5 text-[12px] text-zinc-100 placeholder-zinc-600 focus:outline-none focus:border-zinc-400 transition font-mono"
                                />
                                <button
                                  type="button"
                                  disabled={!gitPushUrl.trim() || isPushingGit}
                                  onClick={() => onQuickGitPush(undefined, "channel")}
                                  className="flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-zinc-100 hover:bg-white disabled:opacity-40 disabled:cursor-not-allowed text-zinc-950 font-medium text-[11px] transition shrink-0 cursor-pointer min-w-[122px]"
                                >
                                  {isPushingGit ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                  ) : (
                                    <Play className="h-3 w-3 fill-current" />
                                  )}
                                  <span>
                                    {isPushingGit
                                      ? "Pushing..."
                                      : showDualRepoInputs
                                      ? "Push Channel"
                                      : "Push to GitHub"}
                                  </span>
                                </button>
                              </div>
                            </div>

                            {showDualRepoInputs && (
                              <div className="space-y-1 pt-2 border-t border-white/[0.06]">
                                <div className="flex items-center justify-between text-[10.5px] px-0.5">
                                  <span className="font-medium text-zinc-300 flex items-center gap-1.5">
                                    <span className="h-1.5 w-1.5 rounded-full bg-purple-400" />
                                    Mock Vendor API
                                    <code className="text-[10px] text-zinc-500 font-mono">(mock-vendor-api)</code>
                                  </span>
                                  <span className="text-[10px] text-zinc-600">Independent push</span>
                                </div>
                                <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                                  <input
                                    type="text"
                                    value={mockGitPushUrl}
                                    onChange={(e) => setMockGitPushUrl(e.target.value)}
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter" && mockGitPushUrl.trim() && !isPushingMockGit) {
                                        onQuickGitPush(undefined, "mock");
                                      }
                                    }}
                                    placeholder="https://github.com/username/mock-vendor-api.git"
                                    className="flex-1 bg-[#141519] border border-white/[0.1] rounded-lg px-3 py-1.5 text-[12px] text-zinc-100 placeholder-zinc-600 focus:outline-none focus:border-zinc-400 transition font-mono"
                                  />
                                  <button
                                    type="button"
                                    disabled={!mockGitPushUrl.trim() || isPushingMockGit}
                                    onClick={() => onQuickGitPush(undefined, "mock")}
                                    className="flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-white/[0.08] hover:bg-white/[0.14] border border-white/[0.1] disabled:opacity-40 disabled:cursor-not-allowed text-zinc-100 font-medium text-[11px] transition shrink-0 cursor-pointer min-w-[122px]"
                                  >
                                    {isPushingMockGit ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <Play className="h-3 w-3 fill-current" />
                                    )}
                                    <span>{isPushingMockGit ? "Pushing..." : "Push Mock"}</span>
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })()}

                      {m.nextAgentSuggestions &&
                        m.nextAgentSuggestions.length > 0 &&
                        !(m.sender !== "user" && typeof m.text === "string" && extractEditableDecisionTable(m.text)) && (
                        <div className="mt-3 pt-2.5 border-t border-white/[0.06] flex flex-wrap items-center gap-2">
                          {m.nextAgentSuggestions.map((sug, sIdx) => {
                            const isUnifiedAction = sug.agentId === "unified";
                            const targetMeta = soloAgentMeta[sug.agentId] || soloAgentMeta.agent1;
                            return (
                              <button
                                key={`${sug.agentId}-${sIdx}`}
                                type="button"
                                title={sug.reason || sug.label}
                                onClick={() => {
                                  if (isUnifiedAction && onSubmitClarification && sug.prompt) {
                                    onSubmitClarification(sug.prompt);
                                    return;
                                  }
                                  setSelectedAgent({
                                    id: targetMeta.id,
                                    name: targetMeta.name,
                                    color: targetMeta.color,
                                  });
                                  if (sug.prompt) {
                                    setInputMessage(sug.prompt);
                                  }
                                  setTimeout(() => chatInputRef.current?.focus(), 0);
                                }}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border text-[11px] font-medium transition cursor-pointer ${
                                  isUnifiedAction
                                    ? "bg-zinc-100 hover:bg-white text-zinc-950 border-zinc-100"
                                    : targetMeta.pillCls
                                }`}
                              >
                                <Play className="h-2.5 w-2.5 fill-current" />
                                <span>{sug.label}</span>
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}

                  {(m.approvalRequired || m.isApprovalCard) && (
                    <ApprovalCard
                      message={m}
                      index={i}
                      onApprove={onApprove}
                      onRequestChanges={onRequestChanges}
                    />
                  )}
                </div>
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>
        </div>
      )}

      <div
        className={
          messages.length === 0
            ? "flex-1 flex flex-col items-center justify-center px-6 pb-12 bg-[#0d0e11]"
            : "px-5 py-3 border-t border-white/[0.07] bg-[#0d0e11]"
        }
      >
        <div className={messages.length === 0 ? "w-full max-w-2xl" : "w-full max-w-3xl mx-auto"}>
          {messages.length === 0 && (
            <div className="text-center mb-6">
              <h2 className="text-[22px] font-medium tracking-tight text-zinc-100">
                What would you like to build?
              </h2>
              <p className="text-[12.5px] text-zinc-500 mt-1.5">
                Describe your project, attach an SRS or ZIP codebase, or switch to Modular Agent mode.
              </p>
            </div>
          )}

          {attachedFiles.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 mb-2">
              {attachedFiles.map((f, i) => (
                <div
                  key={i}
                  className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#16181d] border border-white/[0.1] text-[11.5px] text-zinc-200"
                >
                  <FileText className="h-3.5 w-3.5 text-zinc-400" />
                  <span className="font-medium truncate max-w-[200px]">{f.name}</span>
                  <span className="text-[10px] text-zinc-500">({(f.size / 1024).toFixed(1)} KB)</span>
                  <button
                    type="button"
                    onClick={() => setAttachedFiles((prev) => prev.filter((_, idx) => idx !== i))}
                    className="ml-0.5 text-zinc-500 hover:text-zinc-100 cursor-pointer"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}

          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".pdf,.doc,.docx,.md,.txt,.json,.csv,.zip,.py,.cs,.ts,.tsx,.js"
            className="hidden"
            onChange={(e) => {
              if (e.target.files) {
                const newFiles = Array.from(e.target.files);
                setAttachedFiles((prev) => [...prev, ...newFiles]);
              }
            }}
          />

          <form
            suppressHydrationWarning
            onSubmit={onSendMessage}
            className="border border-white/[0.1] bg-[#16181d] focus-within:border-white/[0.22] rounded-2xl p-2.5 shadow-xl shadow-black/30 transition-colors"
          >
            {currentActiveAgent.id !== "auto" && (
              <div className="flex flex-wrap items-center gap-1.5 px-1.5 pb-2 mb-1.5 border-b border-white/[0.07]">
                <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500 mr-1">
                  Solo Agent:
                </span>
                {[
                  { id: "agent1", short: "A1 Docs", name: "Agent 1: Doc Reviewer", color: "text-emerald-400" },
                  { id: "agent2", short: "A2 Mock", name: "Agent 2: Mock Vendor", color: "text-cyan-400" },
                  { id: "agent3", short: "A3 Coder", name: "Agent 3: Main Coder", color: "text-blue-400" },
                  { id: "agent4", short: "A4 QA", name: "Agent 4: QA Engineer", color: "text-purple-400" },
                  { id: "agent5", short: "A5 Security", name: "Agent 5: Security Reviewer", color: "text-amber-400" },
                ].map((ag) => {
                  const isSelected = currentActiveAgent.id === ag.id;
                  return (
                    <button
                      key={ag.id}
                      type="button"
                      onClick={() => setSelectedAgent({ id: ag.id, name: ag.name, color: ag.color })}
                      className={`px-2 py-0.5 rounded-md text-[11px] font-medium border transition cursor-pointer ${
                        isSelected
                          ? "bg-zinc-100 text-zinc-950 border-zinc-100"
                          : "bg-transparent text-zinc-400 border-white/[0.08] hover:border-white/[0.18] hover:text-zinc-200"
                      }`}
                    >
                      {ag.short}
                    </button>
                  );
                })}
              </div>
            )}

            <textarea
              ref={chatInputRef}
              value={inputMessage}
              onChange={(e) => {
                setInputMessage(e.target.value);
                e.target.style.height = "auto";
                e.target.style.height = `${Math.min(e.target.scrollHeight, 180)}px`;
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  if (e.shiftKey) {
                    setTimeout(() => {
                      if (chatInputRef.current) {
                        chatInputRef.current.style.height = "auto";
                        chatInputRef.current.style.height = `${Math.min(chatInputRef.current.scrollHeight, 180)}px`;
                      }
                    }, 0);
                  } else {
                    e.preventDefault();
                    onSendMessage();
                  }
                }
              }}
              rows={1}
              placeholder={
                currentActiveAgent.id === "agent1"
                  ? "Ask Agent 1 (Docs) to generate or revise TDD & Test Specifications..."
                  : currentActiveAgent.id === "agent2"
                  ? "Ask Agent 2 (Mock API) to build or patch mock-vendor-api..."
                  : currentActiveAgent.id === "agent3"
                  ? "Ask Agent 3 (Main Coder) to write code or surgically patch files..."
                  : currentActiveAgent.id === "agent4"
                  ? "Ask Agent 4 (QA) to run live black-box contract & unit tests..."
                  : currentActiveAgent.id === "agent5"
                  ? "Ask Agent 5 (Security) to run a read-only SAST CWE vulnerability audit..."
                  : attachedFiles.length > 0
                  ? "Describe how to build this specification or project, or ask questions..."
                  : "Ask anything, describe what to build, or attach an SRS..."
              }
              disabled={isSubmitting}
              className="w-full bg-transparent text-[13px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none px-2 py-1 disabled:opacity-50 resize-none min-h-[34px] max-h-44 overflow-y-auto leading-relaxed"
            />

            <div className="flex items-center justify-between pt-2 border-t border-white/[0.06] mt-1">
              <div className="flex items-center gap-1.5 relative">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  title="Attach SRS document (PDF, DOCX, MD, TXT) or Project ZIP (.zip)"
                  className="text-zinc-500 p-1.5 rounded-lg hover:bg-white/[0.06] hover:text-zinc-200 transition cursor-pointer"
                >
                  <Paperclip className="h-4 w-4" />
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setInputMessage((prev) => (prev ? `${prev} @` : "@"));
                    chatInputRef.current?.focus();
                  }}
                  title="Mention an Agent"
                  className="text-zinc-500 p-1.5 rounded-lg hover:bg-white/[0.06] hover:text-zinc-200 transition cursor-pointer"
                >
                  <AtSign className="h-4 w-4" />
                </button>

                <div className="inline-flex items-center rounded-lg bg-[#111216] border border-white/[0.07] p-0.5 text-[11px] ml-1">
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedAgent({ id: "auto", name: "Auto (All Agents)", color: "text-zinc-200" });
                    }}
                    className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                      currentActiveAgent.id === "auto"
                        ? "bg-white/[0.1] text-zinc-100"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                  >
                    Unified Pipeline
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (currentActiveAgent.id === "auto") {
                        const defaultSolo = hasTddOrArtifacts ? soloAgentMeta.agent3 : soloAgentMeta.agent1;
                        setSelectedAgent({
                          id: defaultSolo.id,
                          name: defaultSolo.name,
                          color: defaultSolo.color,
                        });
                      }
                    }}
                    className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                      currentActiveAgent.id !== "auto"
                        ? "bg-white/[0.1] text-zinc-100"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                  >
                    Modular Agent
                  </button>
                </div>
              </div>

              <div className="flex items-center gap-1.5 ml-auto shrink-0">
                {isActive && (
                  <button
                    type="button"
                    onClick={onCancelWorkflow}
                    disabled={isCancelling}
                    title="Stop / Cancel running workflow execution"
                    className="h-7 px-2.5 rounded-lg flex items-center gap-1.5 transition text-[11px] font-medium border bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border-rose-500/35 cursor-pointer disabled:opacity-50"
                  >
                    {isCancelling ? (
                      <>
                        <Loader2 className="h-3 w-3 animate-spin text-rose-300" />
                        <span>Stopping...</span>
                      </>
                    ) : (
                      <>
                        <Square className="h-2.5 w-2.5 fill-rose-300" />
                        <span>Stop</span>
                      </>
                    )}
                  </button>
                )}

                <button
                  type="submit"
                  disabled={isSubmitting || isWorkflowRunning || (!inputMessage.trim() && attachedFiles.length === 0)}
                  className="h-7 w-7 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 flex items-center justify-center transition disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer"
                  title="Send message or build request"
                >
                  {isSubmitting || isWorkflowRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>
          </form>

          <div className="flex items-center justify-between text-[10px] text-zinc-600 px-1 pt-1.5">
            <span>Enter to submit &bull; Shift+Enter for new line</span>
            <span>AAISE Enterprise</span>
          </div>
        </div>
      </div>
    </div>
  );
};
