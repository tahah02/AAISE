"use client";

import React, { useState } from "react";
import { CheckCircle2, Layers, Database, Cpu, Layout, ArrowRight, Loader2, Sparkles } from "lucide-react";
import { FormattedMessageText } from "./FormattedMessageText";

interface ClarificationCardProps {
  messageText: string;
  isAnswered: boolean;
  isSubmitting: boolean;
  onSubmit: (answerText: string) => void;
}

const BACKEND_STACK_PRESETS = [
  { label: "Python (FastAPI)", value: "Python (FastAPI)" },
  { label: ".NET (C#)", value: ".NET (C#)" },
  { label: "Node.js (Express)", value: "Node.js (Express)" },
];

const FRONTEND_STACK_PRESETS = [
  { label: "None (API Only)", value: "None (API Only)" },
  { label: "Next.js (React)", value: "Next.js (React)" },
  { label: "React (Vite)", value: "React (Vite)" },
  { label: "Vue / Angular", value: "Vue.js" },
];

const DATABASE_PRESETS = [
  { label: "SQLite", value: "SQLite" },
  { label: "PostgreSQL", value: "PostgreSQL" },
  { label: "SQL Server", value: "SQL Server" },
];

const ARCHITECTURE_PRESETS = [
  { label: "Monolithic / Layered", value: "Monolithic / Layered" },
  { label: "Clean / Hexagonal", value: "Clean / Hexagonal" },
  { label: "Microservices", value: "Microservices" },
];

export const ClarificationCard: React.FC<ClarificationCardProps> = ({
  messageText,
  isAnswered,
  isSubmitting,
  onSubmit,
}) => {
  const isDiscoveryCard = messageText.includes("Requirement Discovery & Clarification");
  const needsTechStack =
    /Target Tech Stack|programming language \/ framework/i.test(messageText) ||
    (!/Database Engine/i.test(messageText) && !/Architecture Style/i.test(messageText));
  const needsDatabase = /Database Engine/i.test(messageText);
  const needsArchitecture = /Architecture Style/i.test(messageText);

  const [techStack, setTechStack] = useState("Python (FastAPI)");
  const [frontendStack, setFrontendStack] = useState("None (API Only)");
  const [database, setDatabase] = useState("SQLite");
  const [architecture, setArchitecture] = useState("Monolithic / Layered");
  const [discoveryReply, setDiscoveryReply] = useState("");
  const [localSubmitted, setLocalSubmitted] = useState(false);

  const answered = isAnswered || localSubmitted;

  if (answered) {
    return (
      <div className="rounded-lg border border-emerald-500/25 bg-[#121517] px-3.5 py-2.5 flex items-center gap-2.5 text-[12px]">
        <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
        <span className="font-medium text-emerald-300">
          {isDiscoveryCard ? "Requirements Clarified" : "Technical Preferences Confirmed"}
        </span>
        <span className="text-zinc-600">&bull;</span>
        <span className="text-zinc-400">Proceeding with Agent 1 architecture &amp; specification design</span>
      </div>
    );
  }

  if (isDiscoveryCard) {
    const handleDiscoverySubmit = (e: React.FormEvent) => {
      e.preventDefault();
      if (isSubmitting || !discoveryReply.trim()) return;
      setLocalSubmitted(true);
      onSubmit(discoveryReply.trim());
    };
    const handleSkipDefaults = () => {
      if (isSubmitting) return;
      setLocalSubmitted(true);
      onSubmit("Proceed with smart engineering defaults.");
    };

    return (
      <form onSubmit={handleDiscoverySubmit} className="space-y-3.5">
        <FormattedMessageText text={messageText} />
        <textarea
          value={discoveryReply}
          onChange={(e) => setDiscoveryReply(e.target.value)}
          rows={3}
          placeholder="e.g. 1. Add POST /api/v1/auth/login with JWT, 2. Add POST /api/v1/customers and POST /api/v1/accounts..."
          className="w-full rounded-lg bg-[#0d0e11] border border-white/[0.09] focus:border-zinc-400 focus:outline-none px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 transition resize-y"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={isSubmitting || !discoveryReply.trim()}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md bg-zinc-100 hover:bg-white disabled:opacity-40 text-zinc-950 text-[12px] font-medium transition cursor-pointer"
          >
            {isSubmitting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowRight className="h-3.5 w-3.5" />}
            Submit Answers &amp; Design
          </button>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={handleSkipDefaults}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-white/[0.05] hover:bg-white/[0.1] border border-white/[0.1] text-zinc-200 text-[12px] font-medium transition cursor-pointer"
          >
            <Sparkles className="h-3.5 w-3.5 text-zinc-400" />
            Skip &amp; Use Smart Defaults
          </button>
        </div>
      </form>
    );
  }

  const handleConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    const parts: string[] = [];
    if (needsTechStack && techStack.trim()) parts.push(`Backend: ${techStack.trim()}`);
    if (
      needsTechStack &&
      frontendStack.trim() &&
      !frontendStack.trim().toLowerCase().startsWith("none")
    ) {
      parts.push(`Frontend: ${frontendStack.trim()}`);
    }
    if (needsDatabase && database.trim()) parts.push(database.trim());
    if (needsArchitecture && architecture.trim()) parts.push(architecture.trim());
    if (parts.length === 0) return;

    setLocalSubmitted(true);
    onSubmit(parts.join(", "));
  };

  const canSubmit = !isSubmitting && (!needsTechStack || techStack.trim().length > 0);

  return (
    <form onSubmit={handleConfirm} className="space-y-4">
      <div>
        <div className="flex items-center gap-2 text-[13px] font-medium text-zinc-100">
          <span className="h-1.5 w-1.5 rounded-full bg-zinc-300" />
          <span>Technical Preferences Required</span>
        </div>
        <p className="text-[12px] text-zinc-400 mt-1">
          Select a quick option or type your preference below before Agent 1 designs the system.
        </p>
      </div>

      {needsTechStack && (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
              <Cpu className="h-3.5 w-3.5 text-zinc-400" />
              <span>Backend Tech Stack</span>
            </label>
            <div className="flex flex-wrap gap-1.5">
              {BACKEND_STACK_PRESETS.map((opt) => {
                const active = techStack.toLowerCase() === opt.value.toLowerCase();
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setTechStack(opt.value)}
                    className={`px-2.5 py-1 rounded-md text-[11.5px] font-medium border transition cursor-pointer ${
                      active
                        ? "bg-zinc-100 text-zinc-950 border-zinc-100"
                        : "bg-white/[0.03] text-zinc-300 border-white/[0.09] hover:border-white/[0.2]"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
            <input
              type="text"
              value={techStack}
              onChange={(e) => setTechStack(e.target.value)}
              placeholder="e.g. Python (FastAPI), .NET (C#), Node.js (Express)"
              className="w-full rounded-lg bg-[#0d0e11] border border-white/[0.09] focus:border-zinc-400 focus:outline-none px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 transition"
            />
          </div>

          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
              <Layout className="h-3.5 w-3.5 text-zinc-400" />
              <span>Frontend Stack (Optional)</span>
            </label>
            <div className="flex flex-wrap gap-1.5">
              {FRONTEND_STACK_PRESETS.map((opt) => {
                const active = frontendStack.toLowerCase() === opt.value.toLowerCase();
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setFrontendStack(opt.value)}
                    className={`px-2.5 py-1 rounded-md text-[11.5px] font-medium border transition cursor-pointer ${
                      active
                        ? "bg-zinc-100 text-zinc-950 border-zinc-100"
                        : "bg-white/[0.03] text-zinc-300 border-white/[0.09] hover:border-white/[0.2]"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
            <input
              type="text"
              value={frontendStack}
              onChange={(e) => setFrontendStack(e.target.value)}
              placeholder="e.g. None (API Only), Next.js (React), React (Vite), Vue.js"
              className="w-full rounded-lg bg-[#0d0e11] border border-white/[0.09] focus:border-zinc-400 focus:outline-none px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 transition"
            />
          </div>
        </div>
      )}

      {needsDatabase && (
        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
            <Database className="h-3.5 w-3.5 text-zinc-400" />
            <span>Database Engine</span>
          </label>
          <div className="flex flex-wrap gap-1.5">
            {DATABASE_PRESETS.map((opt) => {
              const active = database.toLowerCase() === opt.value.toLowerCase();
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setDatabase(opt.value)}
                  className={`px-2.5 py-1 rounded-md text-[11.5px] font-medium border transition cursor-pointer ${
                    active
                      ? "bg-zinc-100 text-zinc-950 border-zinc-100"
                      : "bg-white/[0.03] text-zinc-300 border-white/[0.09] hover:border-white/[0.2]"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
          <input
            type="text"
            value={database}
            onChange={(e) => setDatabase(e.target.value)}
            placeholder="e.g. SQLite, PostgreSQL, SQL Server"
            className="w-full rounded-lg bg-[#0d0e11] border border-white/[0.09] focus:border-zinc-400 focus:outline-none px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 transition"
          />
        </div>
      )}

      {needsArchitecture && (
        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-zinc-400">
            <Layers className="h-3.5 w-3.5 text-zinc-400" />
            <span>Architecture Style</span>
          </label>
          <div className="flex flex-wrap gap-1.5">
            {ARCHITECTURE_PRESETS.map((opt) => {
              const active = architecture.toLowerCase() === opt.value.toLowerCase();
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setArchitecture(opt.value)}
                  className={`px-2.5 py-1 rounded-md text-[11.5px] font-medium border transition cursor-pointer ${
                    active
                      ? "bg-zinc-100 text-zinc-950 border-zinc-100"
                      : "bg-white/[0.03] text-zinc-300 border-white/[0.09] hover:border-white/[0.2]"
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
          <input
            type="text"
            value={architecture}
            onChange={(e) => setArchitecture(e.target.value)}
            placeholder="e.g. Monolithic / Layered, Clean / Hexagonal"
            className="w-full rounded-lg bg-[#0d0e11] border border-white/[0.09] focus:border-zinc-400 focus:outline-none px-3 py-2 text-[12.5px] text-zinc-100 placeholder:text-zinc-600 transition"
          />
        </div>
      )}

      <div className="pt-1 flex items-center justify-end">
        <button
          type="submit"
          disabled={!canSubmit}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-[12px] font-medium bg-zinc-100 hover:bg-white text-zinc-950 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>Starting Design...</span>
            </>
          ) : (
            <>
              <span>Confirm &amp; Start Design</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </>
          )}
        </button>
      </div>
    </form>
  );
};
