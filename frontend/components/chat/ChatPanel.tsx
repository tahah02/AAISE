"use client";

import React, { useState, useRef, useEffect } from "react";
import {
  Sparkles,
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
  agentToggles,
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
  const [showAgentMenu, setShowAgentMenu] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const chatInputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const soloAgentMeta: Record<string, { id: string; name: string; color: string; pillCls: string }> = {
    agent1: { id: "agent1", name: "Agent 1: Doc Reviewer", color: "text-emerald-400", pillCls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200 hover:bg-emerald-500/20" },
    agent2: { id: "agent2", name: "Agent 2: Mock Vendor", color: "text-cyan-400", pillCls: "border-cyan-500/40 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20" },
    agent3: { id: "agent3", name: "Agent 3: Main Coder", color: "text-blue-400", pillCls: "border-blue-500/40 bg-blue-500/10 text-blue-200 hover:bg-blue-500/20" },
    agent4: { id: "agent4", name: "Agent 4: QA Engineer", color: "text-purple-400", pillCls: "border-purple-500/40 bg-purple-500/10 text-purple-200 hover:bg-purple-500/20" },
    agent5: { id: "agent5", name: "Agent 5: Security Reviewer", color: "text-amber-400", pillCls: "border-amber-500/40 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20" },
    auto: { id: "auto", name: "Auto (All Agents)", color: "text-cyan-400", pillCls: "border-cyan-500/40 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20" },
  };

  const toggleDocExpanded = (msgId: string) => {
    setExpandedDocMessages((prev) => ({
      ...prev,
      [msgId]: !prev[msgId],
    }));
  };

  return (
    <div className="flex-1 flex flex-col min-w-0 bg-[#090b12]">
      {/* Chat Header */}
      <div className="h-10 shrink-0 border-b border-slate-800/60 px-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-slate-200 text-[13px]">Chat & Agent Activity</span>
          <span className="text-[11px] text-slate-500 hidden md:inline">
            Ask, plan, approve and build with autonomous AI agents
          </span>

          {streamStatus !== "idle" && (
            <span className="ml-2 flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] bg-cyan-950/70 border border-cyan-500/30 text-cyan-400">
              <span className="h-1.5 w-1.5 rounded-full bg-cyan-400 animate-pulse" />
              {streamStatus}
            </span>
          )}

          {(isSubmitting || isWorkflowRunning || streamStatus === "streaming" || streamStatus === "running" || isCancelling) && (
            <button
              onClick={onCancelWorkflow}
              disabled={isCancelling}
              className="ml-2 flex items-center gap-1.5 px-2.5 py-0.5 rounded-md text-[10.5px] bg-rose-500/20 border border-rose-500/50 text-rose-300 hover:bg-rose-500/30 transition font-medium cursor-pointer shadow-sm shadow-rose-950/40 disabled:opacity-50"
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

        <button
          onClick={onClearMessages}
          className="text-[11px] text-slate-400 hover:text-white px-2 py-0.5 rounded hover:bg-slate-800/40"
        >
          Clear
        </button>
      </div>

      {/* Messages Scroll Area */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-8 max-w-lg mx-auto">
            <div className="h-12 w-12 rounded-2xl bg-cyan-500/10 border border-cyan-500/30 flex items-center justify-center text-cyan-400 mb-4 shadow-lg shadow-cyan-500/10">
              <Sparkles className="h-6 w-6" />
            </div>
            <h3 className="text-white font-semibold text-[16px] mb-1.5">Fresh Workspace Ready</h3>
            <p className="text-slate-400 text-[12.5px] leading-relaxed mb-6">
              Say &quot;Hi&quot; to converse, or describe any software project to build from scratch.
            </p>
            <div className="grid grid-cols-2 gap-2.5 w-full text-left">
              <button
                onClick={() => setInputMessage("Build a Student Management CRUD API with FastAPI and SQLite.")}
                className="p-3 rounded-xl bg-[#0f1422] border border-slate-800 hover:border-cyan-500/40 text-[11.5px] text-slate-300 transition"
              >
                <span className="font-medium text-white">Student Management API</span>
                <p className="text-[10px] text-slate-500 mt-1">FastAPI CRUD with SQLite persistence</p>
              </button>
              <button
                onClick={() => setInputMessage("Build JWT Authentication service with login, logout and refresh token.")}
                className="p-3 rounded-xl bg-[#0f1422] border border-slate-800 hover:border-cyan-500/40 text-[11.5px] text-slate-300 transition"
              >
                <span className="font-medium text-white">JWT Auth Service</span>
                <p className="text-[10px] text-slate-500 mt-1">Role-based access control & refresh tokens</p>
              </button>
            </div>
          </div>
        ) : (
          messages.map((m, i) => (
            <div key={m.id || `msg-${i}`} className="flex items-start gap-3">
              {m.sender === "user" ? (
                <div className="h-7 w-7 rounded-full bg-slate-700 border border-slate-600 flex items-center justify-center text-xs font-semibold text-white shrink-0 mt-0.5">
                  TH
                </div>
              ) : m.sender === "assistant" ? (
                <div className="h-7 w-7 rounded-full bg-cyan-950 border border-cyan-500 flex items-center justify-center text-cyan-400 shrink-0 mt-0.5">
                  <Bot className="h-3.5 w-3.5" />
                </div>
              ) : m.sender === "agent1" ? (
                <div className="h-7 w-7 rounded-full bg-emerald-950 border border-emerald-500 flex items-center justify-center text-emerald-400 shrink-0 mt-0.5">
                  <FileCode2 className="h-3.5 w-3.5" />
                </div>
              ) : m.sender === "agent4" ? (
                <div className="h-7 w-7 rounded-full bg-purple-950 border border-purple-500 flex items-center justify-center text-purple-400 shrink-0 mt-0.5">
                  <FlaskConical className="h-3.5 w-3.5" />
                </div>
              ) : m.sender === "agent5" ? (
                <div className="h-7 w-7 rounded-full bg-amber-950 border border-amber-500 flex items-center justify-center text-amber-400 shrink-0 mt-0.5">
                  <ShieldCheck className="h-3.5 w-3.5" />
                </div>
              ) : (
                <div className="h-7 w-7 rounded-full bg-blue-950 border border-blue-500 flex items-center justify-center text-blue-400 shrink-0 mt-0.5">
                  <Code2 className="h-3.5 w-3.5" />
                </div>
              )}

              <div className="flex-1 space-y-3 max-w-2xl">
                {!(m.approvalRequired || m.isApprovalCard) && (
                  <div className="bg-[#121624] border border-slate-800 rounded-xl p-3.5 shadow-sm">
                    <div className="flex items-center justify-between mb-1.5">
                      <span className={`font-semibold text-[12px] ${m.sender === "user" ? "text-white" : m.sender === "assistant" ? "text-cyan-400" : m.sender === "agent1" ? "text-emerald-400" : m.sender === "agent4" ? "text-purple-400" : m.sender === "agent5" ? "text-amber-400" : "text-blue-400"}`}>
                        {m.senderName}
                      </span>
                      <span className="text-[10px] text-slate-500">{m.timestamp}</span>
                    </div>

                    {m.text && (() => {
                      const markerIdx = m.text.indexOf("## Attached Specifications:");
                      const hasAttachedDoc = markerIdx !== -1;
                      let promptPart = hasAttachedDoc ? m.text.slice(0, markerIdx).trim() : m.text;
                      const docPart = hasAttachedDoc ? m.text.slice(markerIdx).trim() : "";
                      const docNameMatch = docPart ? docPart.match(/### Document:\s*([^\n\r]+)/) : null;
                      const docName = docNameMatch ? docNameMatch[1].trim() : (m.attachedFiles?.[0]?.name || "Attached Requirements Specification");
                      const isExpanded = Boolean(expandedDocMessages[m.id]);

                      // When interactive QA testResults table is shown below, strip duplicate raw markdown tables from top summary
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
                        m.text.includes("Tech Stack Selection Required");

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

                      return (
                        <div className="space-y-3">
                          {promptPart && (
                            <FormattedMessageText text={promptPart} />
                          )}

                          {(hasAttachedDoc || (m.attachedFiles && m.attachedFiles.length > 0)) && (
                            <div className="rounded-xl border border-cyan-500/40 bg-gradient-to-br from-[#0e1628] to-[#090e1a] p-3 shadow-md shadow-cyan-950/40 transition-all">
                              <div className="flex items-center justify-between gap-3">
                                <div className="flex items-center gap-3 min-w-0">
                                  <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-rose-500/20 to-orange-500/10 border border-rose-500/40 flex items-center justify-center text-rose-400 shrink-0 shadow-sm shadow-rose-950/30">
                                    <FileText className="h-5 w-5" />
                                  </div>
                                  <div className="min-w-0">
                                    <div className="font-semibold text-slate-100 text-[12.5px] truncate max-w-[280px] sm:max-w-md">
                                      {docName}
                                    </div>
                                    <div className="text-[10.5px] text-slate-400 flex items-center gap-2 mt-0.5">
                                      <span className="inline-flex items-center gap-1 text-emerald-400 font-medium">
                                        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                                        Document Ingested
                                      </span>
                                      {docPart && (
                                        <>
                                          <span>&bull;</span>
                                          <span className="text-cyan-400 font-mono">
                                            {docPart.length.toLocaleString()} characters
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
                                    className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-slate-800 hover:bg-slate-700/90 text-slate-200 border border-slate-700 transition shrink-0 cursor-pointer shadow-sm"
                                    title={isExpanded ? "Collapse document text" : "Expand extracted text"}
                                  >
                                    {isExpanded ? (
                                      <>
                                        <ChevronUp className="h-3.5 w-3.5 text-cyan-400" />
                                        <span>Hide</span>
                                      </>
                                    ) : (
                                      <>
                                        <ChevronDown className="h-3.5 w-3.5 text-cyan-400" />
                                        <span>Preview</span>
                                      </>
                                    )}
                                  </button>
                                )}
                              </div>

                              {isExpanded && docPart && (
                                <div className="mt-3 pt-2.5 border-t border-slate-800/80 animate-in fade-in duration-200">
                                  <div className="max-h-80 overflow-y-auto pr-2 scrollbar-thin scrollbar-thumb-slate-700 bg-black/50 p-3 rounded-lg border border-slate-800/90 text-slate-300 text-[11.5px] font-mono leading-relaxed whitespace-pre-wrap select-text">
                                    {docPart}
                                  </div>
                                </div>
                              )}
                            </div>
                          )}

                          {!hasAttachedDoc && !m.attachedFiles?.length && hasInteractiveQaTable && m.text.length > promptPart.length + 100 && (
                            <div className="space-y-2">
                              <div className="flex items-center justify-between text-[11px] text-slate-300 font-medium bg-slate-900/70 px-3 py-1.5 rounded-lg border border-slate-800">
                                <span className="flex items-center gap-1.5">
                                  <Terminal className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                                  <span>Raw Test Runner Logs</span>
                                </span>
                                <button
                                  type="button"
                                  onClick={() => toggleDocExpanded(m.id)}
                                  className="text-[10.5px] text-cyan-400 hover:text-cyan-300 font-medium cursor-pointer"
                                >
                                  {isExpanded ? "Hide" : "View Logs"}
                                </button>
                              </div>
                              {isExpanded && (
                                <div className="max-h-96 overflow-y-auto pr-2 scrollbar-thin scrollbar-thumb-slate-700 bg-black/50 p-3 rounded-lg border border-slate-800 text-slate-300 text-[11.5px] font-mono leading-relaxed whitespace-pre-wrap break-words select-text">
                                  {m.text}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {/* Checklist */}
                    {m.checklist && (
                      <div className="mt-3 space-y-1.5 text-[11.5px] text-slate-300">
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

                    {/* Build Diagnostics Info */}
                    {m.buildInfo && (
                      <div className={`mt-3 rounded-xl border p-3.5 text-[12px] shadow-md transition-all ${
                        m.buildInfo.buildSuccess
                          ? m.buildInfo.wasRepaired
                            ? "bg-[#181408] border-amber-500/40 text-amber-200 shadow-amber-950/20"
                            : "bg-[#081710] border-emerald-500/40 text-emerald-200 shadow-emerald-950/20"
                          : "bg-[#1c0a0a] border-rose-500/60 text-rose-200 shadow-rose-950/30"
                      }`}>
                        <div className="flex items-center justify-between font-mono text-[11px] mb-2 border-b pb-1.5 border-slate-700/50">
                          <span className="font-semibold flex items-center gap-1.5 text-slate-300">
                            <Terminal className="h-3.5 w-3.5 text-cyan-400" />
                            Build Diagnostics &bull; {m.buildInfo.framework || "Compiler"}
                          </span>
                          <span className={`px-2 py-0.5 rounded font-bold text-[10px] tracking-wide uppercase ${
                            m.buildInfo.buildSuccess
                              ? m.buildInfo.wasRepaired ? `Auto-Repaired (Attempt ${m.buildInfo.attempts || 2})` : "Build Verified (0 Errors)"
                              : `Build Failed (Attempt ${m.buildInfo.attempts || 1})`}
                          `}>
                            {m.buildInfo.buildSuccess
                              ? m.buildInfo.wasRepaired ? `Auto-Repaired (Attempt ${m.buildInfo.attempts || 2})` : "Build Verified (0 Errors)"
                              : `Build Failed (Attempt ${m.buildInfo.attempts || 1})`}
                          </span>
                        </div>
                        {m.buildInfo.errorSummary ? (
                          <div className="bg-black/60 rounded-lg p-2.5 text-rose-300 font-mono text-[11px] whitespace-pre-wrap overflow-x-auto max-h-48 scrollbar-thin scrollbar-thumb-rose-900 border border-rose-900/40 select-text leading-relaxed">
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

                    {/* QA Report Summary */}
                    {m.qaReport && (
                      <div className={`mt-3 rounded-xl border p-4 text-[12px] shadow-lg transition-all ${
                        m.qaReport.status === "PASSED"
                          ? "bg-[#081710] border-emerald-500/40 text-emerald-100 shadow-emerald-950/20"
                          : "bg-[#180a0a] border-rose-500/50 text-rose-100 shadow-rose-950/30"
                      }`}>
                        <div className="flex items-center justify-between mb-3 border-b pb-2 border-slate-700/50 font-mono text-[11px]">
                          <div className="flex items-center gap-2">
                            <FlaskConical className={`h-4 w-4 ${m.qaReport.status === "PASSED" ? "text-emerald-400" : "text-rose-400"}`} />
                            <span className="font-semibold text-slate-200">
                              {m.qaReport.liveExecuted ? "Live HTTP Contract Test Report" : "Contract Specification Test Report"}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 text-[10px]">
                            <span className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-bold">
                              {m.qaReport.passedCount} Passed
                            </span>
                            {m.qaReport.failedCount > 0 && (
                              <span className="px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 border border-rose-500/30 font-bold animate-pulse">
                                {m.qaReport.failedCount} Failed
                              </span>
                            )}
                          </div>
                        </div>

                        {/* Test Results Table */}
                        <div className="overflow-x-auto rounded-lg border border-slate-800 bg-black/40">
                          <table className="w-full text-left font-mono text-[11px]">
                            <thead>
                              <tr className="border-b border-slate-800 bg-slate-900/60 text-slate-400 text-[10px] uppercase tracking-wider">
                                <th className="py-2 px-2.5">Status</th>
                                <th className="py-2 px-2">Type / Method</th>
                                <th className="py-2 px-2.5">Target / Scenario</th>
                                <th className="py-2 px-2">Expected</th>
                                <th className="py-2 px-2">Actual</th>
                                <th className="py-2 px-2">Latency</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-800/60">
                              {m.qaReport.testResults.map((tr, idx) => {
                                const isPass = tr.status === "PASSED";
                                const isIntegrationTest = tr.category === "INTEGRATION_TEST" || tr.testKey?.startsWith("IT") || tr.name?.startsWith("IT");
                                const isUnitTest = !isIntegrationTest && (tr.category === "UNIT_TEST" || tr.testKey?.startsWith("UT") || tr.name?.startsWith("UT") || !tr.httpMethod);
                                const methodColor =
                                  isIntegrationTest ? "bg-sky-500/20 text-sky-300 border-sky-500/30" :
                                  isUnitTest ? "bg-purple-500/20 text-purple-300 border-purple-500/30" :
                                  tr.httpMethod === "POST" ? "bg-blue-500/20 text-blue-300 border-blue-500/30" :
                                  tr.httpMethod === "GET" ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/30" :
                                  tr.httpMethod === "DELETE" ? "bg-rose-500/20 text-rose-300 border-rose-500/30" :
                                  "bg-amber-500/20 text-amber-300 border-amber-500/30";
                                const badgeLabel = isIntegrationTest ? "INTEG" : isUnitTest ? "UNIT" : tr.httpMethod;
                                return (
                                  <React.Fragment key={idx}>
                                    <tr className="hover:bg-slate-800/30 transition-colors">
                                      <td className="py-2 px-2.5">
                                        {isPass ? (
                                          <span className="flex items-center gap-1 text-emerald-400 font-bold text-[10.5px]">
                                            <CheckCircle2 className="h-3.5 w-3.5" />
                                            PASS
                                          </span>
                                        ) : (
                                          <span className="flex items-center gap-1 text-rose-400 font-bold text-[10.5px]">
                                            <XCircle className="h-3.5 w-3.5" />
                                            FAIL
                                          </span>
                                        )}
                                      </td>
                                      <td className="py-2 px-2">
                                        <span className={`px-1.5 py-0.5 rounded text-[9.5px] font-bold border ${methodColor}`}>
                                          {badgeLabel}
                                        </span>
                                      </td>
                                      <td className="py-2 px-2.5 font-mono text-slate-200">
                                        {(isUnitTest || isIntegrationTest) ? (
                                          <span className="truncate max-w-[280px] inline-block" title={tr.name || tr.details}>
                                            {tr.testKey ? `${tr.testKey}: ${tr.name || tr.details || 'Assertion'}` : (tr.name || 'Assertion')}
                                          </span>
                                        ) : (
                                          <span>{tr.endpoint}</span>
                                        )}
                                      </td>
                                      <td className="py-2 px-2 text-slate-400">
                                        {tr.expectedStatus}
                                      </td>
                                      <td className={`py-2 px-2 font-bold ${isPass ? "text-emerald-400" : "text-rose-400"}`}>
                                        {tr.actualStatus}
                                      </td>
                                      <td className="py-2 px-2 text-slate-400 text-[10px]">
                                        {tr.latency}
                                      </td>
                                    </tr>
                                    {tr.curlCommand && (
                                      <tr className="bg-black/60">
                                        <td colSpan={6} className="py-1.5 px-3 border-t border-slate-900">
                                          <div className="flex items-center justify-between text-[10px] text-slate-400 mb-0.5">
                                            <span>Reproduction curl:</span>
                                            <button
                                              onClick={() => navigator.clipboard.writeText(tr.curlCommand || "")}
                                              className="hover:text-cyan-300 text-slate-400 flex items-center gap-1 transition-colors"
                                              title="Copy curl command"
                                            >
                                              <Copy className="h-2.5 w-2.5" /> Copy
                                            </button>
                                          </div>
                                          <code className="text-cyan-300/90 text-[10.5px] select-all break-all font-mono">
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

                    {/* Working Tasks */}
                    {m.workingTasks && (
                      <div className="mt-3 space-y-1.5 text-[11.5px] text-slate-300">
                        {m.workingTasks.map((t, idx) => (
                          <div key={idx} className="flex items-center gap-2 text-cyan-300">
                            <span className="h-1.5 w-1.5 rounded-full bg-cyan-400 animate-pulse" />
                            <span>{t}</span>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Telemetry Chips */}
                    {m.telemetry && (
                      <div className="mt-3 pt-2.5 border-t border-slate-800/80 flex flex-wrap items-center gap-2 font-mono text-[11px]">
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-amber-500/10 text-amber-300 border border-amber-500/25 font-semibold">
                          <Zap className="h-3.5 w-3.5 text-amber-400 fill-amber-400/20" />
                          <span>{m.telemetry.totalTokens.toLocaleString()} tokens</span>
                        </span>
                        <span
                          className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-slate-800/80 text-slate-300 border border-slate-700/50"
                          title={
                            m.telemetry.llmLatencySec && m.telemetry.taskDurationSec && m.telemetry.taskDurationSec > m.telemetry.llmLatencySec + 3
                              ? `Task Total Execution: ${m.telemetry.taskDurationLabel || m.telemetry.taskDurationSec + 's'} | LLM Inference: ${m.telemetry.llmLatencySec}s`
                              : `Execution Latency: ${m.telemetry.durationLabel || m.telemetry.latencySec + 's'}`
                          }
                        >
                          <Clock className="h-3 w-3 text-cyan-400" />
                          <span>
                            {m.telemetry.taskDurationLabel || m.telemetry.durationLabel || `${m.telemetry.latencySec}s`}
                            {m.telemetry.llmLatencySec && m.telemetry.taskDurationSec && m.telemetry.taskDurationSec > m.telemetry.llmLatencySec + 3
                              ? ` (LLM: ${m.telemetry.llmLatencySec}s)`
                              : ""}
                          </span>
                        </span>
                        <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md border font-semibold ${
                          m.telemetry.isFreeTier
                            ? "bg-emerald-500/10 text-emerald-300 border-emerald-500/25"
                            : "bg-blue-500/10 text-blue-300 border-blue-500/25"
                        }`}>
                          <span>{m.telemetry.costLabel}</span>
                        </span>
                        <span className="text-[10px] text-slate-500 truncate max-w-[170px]" title={`${m.telemetry.provider || ''}: ${m.telemetry.model}`}>
                          {m.telemetry.model}
                        </span>
                      </div>
                    )}

                    {/* Interactive GitHub Push Quick Action Card with Independent Channel & Mock Inputs */}
                    {(m.text?.includes("Would you like to push this release to GitHub") || (m as any).is_release_completed || (m as any).metadata?.is_release_completed) && (() => {
                      const showDualRepoInputs =
                        Boolean((m as any).has_mock_repo) ||
                        Boolean((m as any).metadata?.has_mock_repo) ||
                        Boolean(m.text?.includes("mock:")) ||
                        hasMockRepo;

                      return (
                        <div className="mt-3 pt-3 border-t border-slate-800 bg-gradient-to-r from-blue-950/40 via-cyan-950/20 to-transparent p-3.5 rounded-xl border border-blue-500/30 space-y-3">
                          <div className="flex items-center gap-2.5">
                            <div className="h-7 w-7 rounded-lg bg-blue-500/20 border border-blue-500/40 flex items-center justify-center text-cyan-400 shrink-0">
                              <GitBranch className="h-4 w-4" />
                            </div>
                            <div className="min-w-0">
                              <div className="text-[12px] font-semibold text-white">Push Release to Remote Git</div>
                              <div className="text-[10px] text-slate-400">
                                {showDualRepoInputs
                                  ? <>Independent remote push for <code className="text-cyan-300">channel-app</code> &amp; <code className="text-purple-300">mock-vendor-api</code> (<code className="text-slate-300">develop</code>)</>
                                  : <>Upload verified branch <code className="text-cyan-300">develop</code> to GitHub / GitLab</>}
                              </div>
                            </div>
                          </div>

                          {/* Row 1: Channel Application */}
                          <div className="space-y-1">
                            {showDualRepoInputs && (
                              <div className="flex items-center justify-between text-[10.5px] px-0.5">
                                <span className="font-semibold text-cyan-300 flex items-center gap-1.5">
                                  <span className="h-1.5 w-1.5 rounded-full bg-cyan-400" />
                                  Channel Application
                                  <code className="text-[10px] text-slate-400 font-mono">(channel-app)</code>
                                </span>
                                <span className="text-[10px] text-slate-500">Independent push</span>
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
                                className="flex-1 bg-slate-900/90 border border-slate-700/80 rounded-lg px-3 py-1.5 text-[12px] text-white placeholder-slate-500 focus:outline-none focus:border-cyan-500 transition font-mono"
                              />
                              <button
                                type="button"
                                disabled={!gitPushUrl.trim() || isPushingGit}
                                onClick={() => onQuickGitPush(undefined, "channel")}
                                className="flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-500 hover:to-blue-500 disabled:opacity-50 disabled:cursor-not-allowed text-white font-medium text-[11px] shadow-md shadow-cyan-950/50 transition shrink-0 cursor-pointer min-w-[122px]"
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

                          {/* Row 2: Mock Vendor API (Independent) */}
                          {showDualRepoInputs && (
                            <div className="space-y-1 pt-2 border-t border-slate-800/70">
                              <div className="flex items-center justify-between text-[10.5px] px-0.5">
                                <span className="font-semibold text-purple-300 flex items-center gap-1.5">
                                  <span className="h-1.5 w-1.5 rounded-full bg-purple-400" />
                                  Mock Vendor API
                                  <code className="text-[10px] text-slate-400 font-mono">(mock-vendor-api)</code>
                                </span>
                                <span className="text-[10px] text-slate-500">Independent push</span>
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
                                  className="flex-1 bg-slate-900/90 border border-slate-700/80 rounded-lg px-3 py-1.5 text-[12px] text-white placeholder-slate-500 focus:outline-none focus:border-purple-500 transition font-mono"
                                />
                                <button
                                  type="button"
                                  disabled={!mockGitPushUrl.trim() || isPushingMockGit}
                                  onClick={() => onQuickGitPush(undefined, "mock")}
                                  className="flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed text-white font-medium text-[11px] shadow-md shadow-purple-950/50 transition shrink-0 cursor-pointer min-w-[122px]"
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

                    {/* Clickable Next-Agent Suggestions (Modular Mode & Boundary Switch) */}
                    {m.nextAgentSuggestions && m.nextAgentSuggestions.length > 0 && (
                      <div className="mt-3 pt-2.5 border-t border-slate-800/80 flex flex-wrap items-center gap-2">
                        {m.nextAgentSuggestions.map((sug, sIdx) => {
                          const targetMeta = soloAgentMeta[sug.agentId] || soloAgentMeta.agent1;
                          return (
                            <button
                              key={`${sug.agentId}-${sIdx}`}
                              type="button"
                              title={sug.reason || sug.label}
                              onClick={() => {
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
                              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] font-medium transition cursor-pointer ${targetMeta.pillCls}`}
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

                {/* Human Approval Card */}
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
          ))
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Bottom Chat Input Box */}
      <div className="p-3 border-t border-slate-800/80 bg-[#0a0d14]">
        {/* Attached Files Preview Chips */}
        {attachedFiles.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 mb-2">
            {attachedFiles.map((f, i) => (
              <div
                key={i}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[#141b2b] border border-cyan-500/40 text-[11.5px] text-cyan-300 shadow-sm"
              >
                <FileText className="h-3.5 w-3.5" />
                <span className="font-medium truncate max-w-[200px]">{f.name}</span>
                <span className="text-[10px] text-slate-500">({(f.size / 1024).toFixed(1)} KB)</span>
                <button
                  type="button"
                  onClick={() => setAttachedFiles((prev) => prev.filter((_, idx) => idx !== i))}
                  className="ml-1 text-slate-400 hover:text-white"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        {/* Hidden File Input for PDF / DOCX / MD / TXT */}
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
          className="border border-slate-800 bg-[#101420] focus-within:border-cyan-500/60 shadow-md shadow-cyan-950/20 rounded-xl p-2 transition-all duration-300"
        >
          {/* Modular Solo-Agent Strip (visible when Modular mode is active) */}
          {currentActiveAgent.id !== "auto" && (
            <div className="flex flex-wrap items-center gap-1.5 px-1.5 pb-2 mb-1.5 border-b border-slate-800/70">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mr-1">
                Solo Agent:
              </span>
              {[
                { id: "agent1", short: "A1 Docs", name: "Agent 1: Doc Reviewer", color: "text-emerald-400", activeCls: "bg-emerald-500/20 text-emerald-200 border-emerald-400/60", enabled: true },
                { id: "agent2", short: "A2 Mock", name: "Agent 2: Mock Vendor", color: "text-cyan-400", activeCls: "bg-cyan-500/20 text-cyan-200 border-cyan-400/60", enabled: true },
                { id: "agent3", short: "A3 Coder", name: "Agent 3: Main Coder", color: "text-blue-400", activeCls: "bg-blue-500/20 text-blue-200 border-blue-400/60", enabled: true },
                { id: "agent4", short: "A4 QA", name: "Agent 4: QA Engineer", color: "text-purple-400", activeCls: "bg-purple-500/20 text-purple-200 border-purple-400/60", enabled: true },
                { id: "agent5", short: "A5 Security", name: "Agent 5: Security Reviewer", color: "text-amber-400", activeCls: "bg-amber-500/20 text-amber-200 border-amber-400/60", enabled: true },
              ].map((ag) => {
                const isSelected = currentActiveAgent.id === ag.id;
                return (
                  <button
                    key={ag.id}
                    type="button"
                    onClick={() => setSelectedAgent({ id: ag.id, name: ag.name, color: ag.color })}
                    className={`px-2 py-0.5 rounded-md text-[11px] font-medium border transition cursor-pointer ${
                      isSelected
                        ? ag.activeCls
                        : "bg-[#0a0f1c] text-slate-400 border-slate-800 hover:border-slate-600 hover:text-slate-200"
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
                : "Describe your software project, ask a question, or say 'Hi'..."
            }
            disabled={isSubmitting}
            className="w-full bg-transparent text-[13px] text-slate-200 placeholder:text-slate-600 focus:outline-none px-2 py-1 disabled:opacity-50 resize-none min-h-[32px] max-h-44 overflow-y-auto leading-relaxed"
          />

          <div className="flex items-center justify-between pt-2 border-t border-slate-800/50 mt-1">
            <div className="flex items-center gap-2 relative">
              {/* Paperclip Button */}
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                title="Attach SRS document (PDF, DOCX, MD, TXT) or Project ZIP (.zip)"
                className="text-slate-500 p-1.5 rounded-lg hover:bg-slate-800/70 hover:text-cyan-400 transition"
              >
                <Paperclip className="h-4 w-4" />
              </button>

              {/* @ Mention Button */}
              <button
                type="button"
                onClick={() => {
                  setInputMessage((prev) => (prev ? `${prev} @` : "@"));
                  chatInputRef.current?.focus();
                }}
                title="Mention an Agent"
                className="text-slate-500 p-1.5 rounded-lg hover:bg-slate-800/70 hover:text-cyan-400 transition"
              >
                <AtSign className="h-4 w-4" />
              </button>

              {/* Unified Pipeline vs. Modular Solo-Agent Mode Switcher */}
              <div className="inline-flex items-center rounded-lg bg-[#090d17] border border-slate-800 p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => {
                    setSelectedAgent({ id: "auto", name: "Auto (All Agents)", color: "text-cyan-400" });
                    setShowAgentMenu(false);
                  }}
                  className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                    currentActiveAgent.id === "auto"
                      ? "bg-cyan-500/20 text-cyan-200 border border-cyan-500/40 shadow-sm"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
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
                    setShowAgentMenu(false);
                  }}
                  className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                    currentActiveAgent.id !== "auto"
                      ? "bg-blue-500/20 text-blue-200 border border-blue-500/40 shadow-sm"
                      : "text-slate-400 hover:text-slate-200 border border-transparent"
                  }`}
                >
                  Modular Agent
                </button>
              </div>
            </div>

            {/* Controls: Stop + Send buttons */}
            <div className="flex items-center gap-1.5 ml-auto shrink-0">
              <button
                type="button"
                onClick={onCancelWorkflow}
                disabled={isCancelling || (!isSubmitting && !isWorkflowRunning && streamStatus !== "streaming" && streamStatus !== "running")}
                title={
                  (isSubmitting || isWorkflowRunning || streamStatus === "streaming" || streamStatus === "running")
                    ? "Stop / Cancel running workflow execution"
                    : "No active workflow to stop"
                }
                className={`h-7 px-2.5 rounded-lg flex items-center gap-1.5 transition text-[11px] font-medium border ${
                  (isSubmitting || isWorkflowRunning || streamStatus === "streaming" || streamStatus === "running")
                    ? "bg-rose-600 hover:bg-rose-500 text-white border-rose-500/60 shadow-md shadow-rose-950/40 animate-pulse cursor-pointer"
                    : "bg-slate-900/60 text-slate-500 border-slate-800 opacity-40 cursor-not-allowed"
                }`}
              >
                {isCancelling ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin text-rose-300" />
                    <span>Stopping...</span>
                  </>
                ) : (
                  <>
                    <Square className={`h-2.5 w-2.5 ${(isSubmitting || isWorkflowRunning || streamStatus === "streaming" || streamStatus === "running") ? "fill-white" : "fill-slate-600"}`} />
                    <span>Stop</span>
                  </>
                )}
              </button>

              <button
                type="submit"
                disabled={isSubmitting || isWorkflowRunning || (!inputMessage.trim() && attachedFiles.length === 0)}
                className="h-7 w-7 rounded-lg text-white flex items-center justify-center transition shadow-md disabled:opacity-40 cursor-pointer bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-500 hover:to-blue-500 shadow-blue-600/30"
                title="Send message or build request"
              >
                {isSubmitting || isWorkflowRunning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>
        </form>

        <div className="flex items-center justify-between text-[10px] text-slate-600 px-1 pt-1.5">
          <span>Enter to submit &nbsp;|&nbsp; Conversational greetings & full specs both supported</span>
          <span>AAISE v1.0 Enterprise</span>
        </div>
      </div>
    </div>
  );
};
