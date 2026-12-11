"use client";

import React, { useState } from "react";
import { CheckCircle2, Layers, Database, Cpu, Layout, ArrowRight, Loader2 } from "lucide-react";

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
  const needsTechStack =
    /Target Tech Stack|programming language \/ framework/i.test(messageText) ||
    (!/Database Engine/i.test(messageText) && !/Architecture Style/i.test(messageText));
  const needsDatabase = /Database Engine/i.test(messageText);
  const needsArchitecture = /Architecture Style/i.test(messageText);

  const [techStack, setTechStack] = useState("Python (FastAPI)");
  const [frontendStack, setFrontendStack] = useState("None (API Only)");
  const [database, setDatabase] = useState("SQLite");
  const [architecture, setArchitecture] = useState("Monolithic / Layered");
  const [localSubmitted, setLocalSubmitted] = useState(false);

  const answered = isAnswered || localSubmitted;

  if (answered) {
    return (
      <div className="rounded-lg border border-emerald-500/25 bg-emerald-950/15 px-3.5 py-2.5 flex items-center gap-2.5 text-[12px]">
        <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
        <span className="font-semibold text-emerald-300">Technical Preferences Confirmed</span>
        <span className="text-slate-600">&bull;</span>
        <span className="text-slate-400">Proceeding with Agent 1 architecture &amp; specification design</span>
      </div>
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
        <div className="flex items-center gap-2 text-[13px] font-semibold text-slate-100">
          <span className="h-2 w-2 rounded-full bg-cyan-400" />
          <span>Technical Preferences Required</span>
        </div>
        <p className="text-[12px] text-slate-400 mt-1">
          Your requirements deferred these choices. Select a quick option or type your preference below before Agent 1 designs the system.
        </p>
      </div>

      {needsTechStack && (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
              <Cpu className="h-3.5 w-3.5 text-cyan-400" />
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
                        ? "bg-cyan-500/20 text-cyan-200 border-cyan-400/60"
                        : "bg-[#0c111e] text-slate-300 border-slate-700/80 hover:border-slate-500"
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
              className="w-full rounded-lg bg-[#090d17] border border-slate-700/80 focus:border-cyan-500/70 focus:outline-none px-3 py-2 text-[12.5px] text-slate-100 placeholder:text-slate-500 transition"
            />
          </div>

          <div className="space-y-1.5">
            <label className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
              <Layout className="h-3.5 w-3.5 text-purple-400" />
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
                        ? "bg-purple-500/20 text-purple-200 border-purple-400/60"
                        : "bg-[#0c111e] text-slate-300 border-slate-700/80 hover:border-slate-500"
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
              className="w-full rounded-lg bg-[#090d17] border border-slate-700/80 focus:border-purple-500/70 focus:outline-none px-3 py-2 text-[12.5px] text-slate-100 placeholder:text-slate-500 transition"
            />
          </div>
        </div>
      )}

      {needsDatabase && (
        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
            <Database className="h-3.5 w-3.5 text-emerald-400" />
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
                      ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/60"
                      : "bg-[#0c111e] text-slate-300 border-slate-700/80 hover:border-slate-500"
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
            className="w-full rounded-lg bg-[#090d17] border border-slate-700/80 focus:border-emerald-500/70 focus:outline-none px-3 py-2 text-[12.5px] text-slate-100 placeholder:text-slate-500 transition"
          />
        </div>
      )}

      {needsArchitecture && (
        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
            <Layers className="h-3.5 w-3.5 text-indigo-400" />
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
                      ? "bg-indigo-500/20 text-indigo-200 border-indigo-400/60"
                      : "bg-[#0c111e] text-slate-300 border-slate-700/80 hover:border-slate-500"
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
            className="w-full rounded-lg bg-[#090d17] border border-slate-700/80 focus:border-indigo-500/70 focus:outline-none px-3 py-2 text-[12.5px] text-slate-100 placeholder:text-slate-500 transition"
          />
        </div>
      )}

      <div className="pt-1 flex items-center justify-end">
        <button
          type="submit"
          disabled={!canSubmit}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-[12px] font-semibold bg-cyan-500 hover:bg-cyan-400 text-slate-950 disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer shadow-sm"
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
