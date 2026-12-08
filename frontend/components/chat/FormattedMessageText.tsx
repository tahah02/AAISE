"use client";

import React from "react";

function parseInline(text: string): React.ReactNode[] {
  const tokenRegex = /(\[[^\]]+\]\(https?:\/\/[^)]+\)|`[^`]+`|\*\*[^*]+\*\*|\*(?!\s)[^*]+(?<!\s)\*)/g;
  const parts = text.split(tokenRegex);

  return parts.map((part, i) => {
    if (!part) return null;

    const linkMatch = part.match(/^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/);
    if (linkMatch) {
      return (
        <a
          key={i}
          href={linkMatch[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-cyan-400 hover:text-cyan-300 underline decoration-cyan-500/40 underline-offset-2 transition-colors"
        >
          {linkMatch[1]}
        </a>
      );
    }

    if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
      return (
        <strong key={i} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }

    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      const inner = part.slice(1, -1);
      const isPass = inner === "PASSED" || inner.startsWith("PASSED (") || inner.startsWith("VERIFIED");
      const isFail = inner === "FAILED" || inner.startsWith("FAILED (") || inner === "CRITICAL" || inner === "HIGH";
      const badgeTone = isPass
        ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30 font-semibold"
        : isFail
        ? "bg-rose-500/15 text-rose-300 border-rose-500/30 font-semibold"
        : "bg-slate-800/90 text-cyan-300 border-slate-700/60";
      return (
        <code
          key={i}
          className={`${badgeTone} px-1.5 py-0.5 rounded text-[11px] font-mono border`}
        >
          {inner}
        </code>
      );
    }

    if (part.startsWith("*") && part.endsWith("*") && part.length >= 3) {
      return (
        <em key={i} className="italic text-slate-400 text-[12px]">
          {part.slice(1, -1)}
        </em>
      );
    }

    return <span key={i}>{part}</span>;
  });
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.startsWith("|")) return false;
  return /^\|[\s:-]+(\|[\s:-]+)+\|?$/.test(trimmed);
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

export function FormattedMessageText({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const rawLine = lines[i];
    const trimmed = rawLine.trim();

    if (!trimmed) {
      blocks.push(<div key={`sp-${i}`} className="h-1.5" />);
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith("```")) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre
          key={`code-${i}`}
          className="my-2 p-3 rounded-lg bg-[#080c15] border border-slate-800/90 text-[11px] font-mono text-slate-300 overflow-x-auto max-h-56 overflow-y-auto leading-relaxed whitespace-pre-wrap break-words"
        >
          {codeLines.join("\n")}
        </pre>
      );
      continue;
    }

    // Markdown table
    if (
      trimmed.startsWith("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(rawLine);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div
          key={`tbl-${i}`}
          className="my-2.5 overflow-x-auto rounded-lg border border-slate-800/90 bg-[#090d16]"
        >
          <table className="w-full text-left border-collapse text-[11.5px]">
            <thead>
              <tr className="bg-slate-900/90 text-[10px] uppercase tracking-wider text-slate-400 border-b border-slate-800">
                {headers.map((h, hIdx) => (
                  <th key={hIdx} className="py-2 px-2.5 font-semibold whitespace-nowrap">
                    {parseInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {rows.map((row, rIdx) => (
                <tr key={rIdx} className="hover:bg-slate-800/30 transition-colors">
                  {row.map((cell, cIdx) => (
                    <td key={cIdx} className="py-2 px-2.5 text-slate-300 align-top leading-snug">
                      {parseInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Horizontal rule
    if (/^-{3,}$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="border-slate-800/80 my-2.5" />);
      i += 1;
      continue;
    }

    // Blockquote / Callout
    if (trimmed.startsWith("> ")) {
      blocks.push(
        <div
          key={`bq-${i}`}
          className="my-1.5 border-l-2 border-cyan-500/60 bg-cyan-950/20 px-3 py-1.5 rounded-r-lg text-[12px] text-slate-200"
        >
          {parseInline(trimmed.slice(2))}
        </div>
      );
      i += 1;
      continue;
    }

    // Headings
    if (trimmed.startsWith("#### ")) {
      blocks.push(
        <h5 key={`h4-${i}`} className="font-semibold text-slate-200 text-[12px] uppercase tracking-wider mt-3 mb-1.5">
          {parseInline(trimmed.slice(5))}
        </h5>
      );
      i += 1;
      continue;
    }
    if (trimmed.startsWith("### ")) {
      blocks.push(
        <h4 key={`h3-${i}`} className="font-semibold text-white text-[13.5px] mt-2 mb-1 tracking-tight">
          {parseInline(trimmed.slice(4))}
        </h4>
      );
      i += 1;
      continue;
    }
    if (trimmed.startsWith("## ")) {
      blocks.push(
        <h3 key={`h2-${i}`} className="font-bold text-white text-[14px] mt-2.5 mb-1 tracking-tight">
          {parseInline(trimmed.slice(3))}
        </h3>
      );
      i += 1;
      continue;
    }

    // Numbered list item
    const numMatch = trimmed.match(/^(\d+)\.\s+(.*)$/);
    if (numMatch) {
      blocks.push(
        <div key={`ol-${i}`} className="flex items-start gap-2 ml-1 py-0.5">
          <span className="text-[11px] font-mono font-semibold text-cyan-400 bg-cyan-950/60 border border-cyan-500/30 rounded px-1.5 py-0.2 shrink-0 mt-0.5">
            {numMatch[1]}
          </span>
          <div className="flex-1 text-slate-200">{parseInline(numMatch[2])}</div>
        </div>
      );
      i += 1;
      continue;
    }

    // Bullet list item
    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      blocks.push(
        <div key={`ul-${i}`} className="flex items-start gap-2 ml-1">
          <span className="text-cyan-500/70 select-none mt-0.5">&bull;</span>
          <div className="flex-1">{parseInline(trimmed.slice(2))}</div>
        </div>
      );
      i += 1;
      continue;
    }

    blocks.push(
      <div key={`p-${i}`}>{parseInline(rawLine)}</div>
    );
    i += 1;
  }

  return (
    <div className="space-y-1 text-slate-200 leading-relaxed text-[13px] break-words">
      {blocks}
    </div>
  );
}
