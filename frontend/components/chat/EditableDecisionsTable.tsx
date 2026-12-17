"use client";

import React, { useState } from "react";
import { CheckCircle2, Loader2, Pencil, Play } from "lucide-react";
import { FormattedMessageText } from "./FormattedMessageText";

export interface DecisionRow {
  decision: string;
  value: string;
}

export interface ParsedDecisionTable {
  beforeText: string;
  headerLeft: string;
  headerRight: string;
  rows: DecisionRow[];
  afterText: string;
}

const LEFT_HEADER_RE = /^(?:decision|parameter|concern|area|setting|topic|dimension|item)$/i;
const RIGHT_HEADER_RE = /^(?:default|proposed default|recommendation|recommended default|value|choice|decision)$/i;

function splitMdRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

function isMdTableSep(line: string): boolean {
  const t = line.trim();
  return t.startsWith("|") && /^\|[\s:-]+(\|[\s:-]+)+\|?$/.test(t);
}

function stripInlineMd(val: string): string {
  return val.replace(/`/g, "").replace(/\*\*/g, "").trim();
}

export function extractEditableDecisionTable(markdown: string): ParsedDecisionTable | null {
  if (!markdown || !markdown.includes("|")) return null;
  const lines = markdown.split("\n");

  for (let i = 0; i < lines.length - 2; i++) {
    const line = lines[i].trim();
    if (!line.startsWith("|") || !isMdTableSep(lines[i + 1])) continue;

    const headers = splitMdRow(line).map(stripInlineMd);
    if (headers.length !== 2) continue;
    if (!LEFT_HEADER_RE.test(headers[0]) || !RIGHT_HEADER_RE.test(headers[1])) continue;
    // Skip confirmed/locked summary tables (e.g. "Confirmed Decisions" where user already answered)
    if (headers[0].toLowerCase() === "parameter" && headers[1].toLowerCase() === "decision") continue;

    const rows: DecisionRow[] = [];
    let endIdx = i + 2;
    while (endIdx < lines.length && lines[endIdx].trim().startsWith("|")) {
      const cells = splitMdRow(lines[endIdx]);
      if (cells.length >= 2 && stripInlineMd(cells[0])) {
        rows.push({
          decision: stripInlineMd(cells[0]),
          value: stripInlineMd(cells[1]),
        });
      }
      endIdx++;
    }

    if (rows.length >= 2) {
      return {
        beforeText: lines.slice(0, i).join("\n").trim(),
        headerLeft: headers[0],
        headerRight: headers[1],
        rows,
        afterText: lines.slice(endIdx).join("\n").trim(),
      };
    }
  }

  return null;
}

interface EditableDecisionsTableProps {
  parsed: ParsedDecisionTable;
  isAnswered: boolean;
  isSubmitting: boolean;
  onSubmit: (answerText: string) => void;
}

export const EditableDecisionsTable: React.FC<EditableDecisionsTableProps> = ({
  parsed,
  isAnswered,
  isSubmitting,
  onSubmit,
}) => {
  const [values, setValues] = useState<string[]>(() => parsed.rows.map((r) => r.value));
  const [localSubmitted, setLocalSubmitted] = useState(false);

  const locked = isAnswered || localSubmitted;
  const hasEdits = values.some((v, idx) => v.trim() !== parsed.rows[idx].value.trim());

  const handleConfirm = (e: React.FormEvent) => {
    e.preventDefault();
    if (locked || isSubmitting) return;
    const summaryLines = parsed.rows.map((r, idx) => `- ${r.decision}: ${(values[idx] || r.value).trim()}`);
    const payload = `Confirmed Decisions:\n${summaryLines.join("\n")}\n\nProceed with these confirmed decisions and start building.`;
    setLocalSubmitted(true);
    onSubmit(payload);
  };

  return (
    <form onSubmit={handleConfirm} className="space-y-3">
      {parsed.beforeText && <FormattedMessageText text={parsed.beforeText} />}

      <div className="my-2.5 overflow-x-auto rounded-lg border border-white/[0.1] bg-[#0e0f13]">
        <div className="flex items-center justify-between px-3 py-1.5 border-b border-white/[0.07] bg-white/[0.02]">
          <span className="text-[10.5px] font-medium uppercase tracking-wider text-zinc-400">
            {locked ? "Confirmed Configuration" : "Click any value to edit before starting"}
          </span>
          {locked ? (
            <span className="inline-flex items-center gap-1 text-[10.5px] text-emerald-400 font-medium">
              <CheckCircle2 className="h-3 w-3" />
              Confirmed
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 text-[10.5px] text-zinc-500">
              <Pencil className="h-3 w-3" />
              {hasEdits ? "Modified" : "Editable"}
            </span>
          )}
        </div>
        <table className="w-full text-left border-collapse text-[12px]">
          <thead>
            <tr className="bg-white/[0.03] text-[10px] uppercase tracking-wider text-zinc-400 border-b border-white/[0.08]">
              <th className="py-2 px-3 font-medium w-[34%]">{parsed.headerLeft}</th>
              <th className="py-2 px-3 font-medium">{parsed.headerRight}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/[0.06]">
            {parsed.rows.map((row, idx) => {
              const isModified = values[idx].trim() !== row.value.trim();
              return (
                <tr key={`${row.decision}-${idx}`} className="hover:bg-white/[0.02] transition-colors">
                  <td className="py-2 px-3 text-zinc-200 font-medium align-middle whitespace-nowrap">
                    {row.decision}
                  </td>
                  <td className="py-1.5 px-2.5 align-middle">
                    {locked ? (
                      <span className="text-zinc-300 px-1.5 py-0.5 block">{values[idx]}</span>
                    ) : (
                      <input
                        type="text"
                        value={values[idx]}
                        onChange={(e) => {
                          const next = [...values];
                          next[idx] = e.target.value;
                          setValues(next);
                        }}
                        className={`w-full rounded-md bg-[#0a0b0e] border px-2.5 py-1 text-[12px] text-zinc-100 focus:outline-none transition ${
                          isModified
                            ? "border-sky-500/50 focus:border-sky-400"
                            : "border-white/[0.08] hover:border-white/[0.18] focus:border-zinc-400"
                        }`}
                      />
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {parsed.afterText && <FormattedMessageText text={parsed.afterText} />}

      {!locked && (
        <div className="pt-1 flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md bg-zinc-100 hover:bg-white disabled:opacity-50 text-zinc-950 text-[11.5px] font-medium transition cursor-pointer"
          >
            {isSubmitting ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Play className="h-3 w-3 fill-current" />
            )}
            <span>{hasEdits ? "Confirm Changes & Start Pipeline" : "Confirm Defaults & Start Pipeline"}</span>
          </button>
          <span className="text-[11px] text-zinc-500">
            Press Enter to submit or continue chatting below
          </span>
        </div>
      )}
    </form>
  );
};
