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
          className="text-zinc-100 hover:text-white underline decoration-zinc-500 underline-offset-2 transition-colors"
        >
          {linkMatch[1]}
        </a>
      );
    }

    if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
      const boldInner = part.slice(2, -2);
      if (boldInner.startsWith("`") && boldInner.endsWith("`") && boldInner.length >= 2) {
        return (
          <code
            key={i}
            className="bg-white/[0.08] text-zinc-100 border-white/[0.12] px-1.5 py-0.5 rounded text-[11px] font-mono font-semibold border"
          >
            {boldInner.slice(1, -1)}
          </code>
        );
      }
      return (
        <strong key={i} className="font-semibold text-zinc-100">
          {boldInner}
        </strong>
      );
    }

    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      const inner = part.slice(1, -1);
      const isPass = inner === "PASSED" || inner.startsWith("PASSED (") || inner.startsWith("VERIFIED");
      const isFail = inner === "FAILED" || inner.startsWith("FAILED (") || inner === "CRITICAL" || inner === "HIGH";
      const httpMatch = inner.match(/^(GET|POST|PUT|PATCH|DELETE)\s+(\/.*)$/);
      if (httpMatch) {
        const method = httpMatch[1];
        const route = httpMatch[2];
        const methodTone =
          method === "GET"
            ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/25"
            : method === "POST"
            ? "bg-sky-500/15 text-sky-300 border-sky-500/25"
            : method === "DELETE"
            ? "bg-rose-500/15 text-rose-300 border-rose-500/25"
            : "bg-amber-500/15 text-amber-300 border-amber-500/25";
        return (
          <span
            key={i}
            className="inline-flex items-center gap-1.5 align-middle font-mono text-[11px] bg-white/[0.04] border border-white/[0.08] rounded px-1.5 py-0.5"
          >
            <span className={`${methodTone} px-1 py-0 rounded text-[9.5px] font-semibold border`}>
              {method}
            </span>
            <span className="text-zinc-200">{route}</span>
          </span>
        );
      }
      const badgeTone = isPass
        ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/25 font-medium"
        : isFail
        ? "bg-rose-500/15 text-rose-300 border-rose-500/25 font-medium"
        : "bg-white/[0.06] text-zinc-200 border-white/[0.09]";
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
        <em key={i} className="italic text-zinc-400 text-[12px]">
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

    if (trimmed.startsWith("```")) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <div
          key={`code-${i}`}
          className="my-2 rounded-lg bg-[#0a0b0e] border border-white/[0.08] overflow-hidden"
        >
          {lang && (
            <div className="px-3 py-1 border-b border-white/[0.06] bg-white/[0.02] text-[10px] font-mono uppercase tracking-wider text-zinc-500">
              {lang}
            </div>
          )}
          <pre className="p-3 text-[11px] font-mono text-zinc-300 overflow-x-auto max-h-72 overflow-y-auto leading-relaxed whitespace-pre-wrap break-words select-text">
            {codeLines.join("\n")}
          </pre>
        </div>
      );
      continue;
    }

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
          className="my-2.5 overflow-x-auto rounded-lg border border-white/[0.08] bg-[#0e0f13]"
        >
          <table className="w-full text-left border-collapse text-[11.5px]">
            <thead>
              <tr className="bg-white/[0.03] text-[10px] uppercase tracking-wider text-zinc-400 border-b border-white/[0.08]">
                {headers.map((h, hIdx) => (
                  <th key={hIdx} className="py-2 px-2.5 font-medium whitespace-nowrap">
                    {parseInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {rows.map((row, rIdx) => (
                <tr key={rIdx} className="hover:bg-white/[0.02] transition-colors">
                  {row.map((cell, cIdx) => (
                    <td key={cIdx} className="py-2 px-2.5 text-zinc-300 align-top leading-snug">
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

    if (/^-{3,}$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="border-white/[0.08] my-2.5" />);
      i += 1;
      continue;
    }

    if (trimmed.startsWith("> ")) {
      blocks.push(
        <div
          key={`bq-${i}`}
          className="my-1.5 border-l-2 border-zinc-500 bg-white/[0.03] px-3 py-1.5 rounded-r-md text-[12px] text-zinc-300"
        >
          {parseInline(trimmed.slice(2))}
        </div>
      );
      i += 1;
      continue;
    }

    if (trimmed.startsWith("#### ")) {
      blocks.push(
        <h5 key={`h4-${i}`} className="font-semibold text-zinc-200 text-[12.5px] mt-3 mb-1.5 tracking-tight">
          {parseInline(trimmed.slice(5))}
        </h5>
      );
      i += 1;
      continue;
    }
    if (trimmed.startsWith("### ")) {
      blocks.push(
        <h4 key={`h3-${i}`} className="font-semibold text-zinc-100 text-[13.5px] mt-3.5 mb-1.5 tracking-tight">
          {parseInline(trimmed.slice(4))}
        </h4>
      );
      i += 1;
      continue;
    }
    if (trimmed.startsWith("## ")) {
      blocks.push(
        <h3 key={`h2-${i}`} className="font-semibold text-zinc-100 text-[15px] mt-4 mb-2 pb-1 border-b border-white/[0.07] tracking-tight">
          {parseInline(trimmed.slice(3))}
        </h3>
      );
      i += 1;
      continue;
    }
    if (trimmed.startsWith("# ")) {
      blocks.push(
        <h2 key={`h1-${i}`} className="font-semibold text-white text-[17px] mt-2 mb-2.5 pb-1.5 border-b border-white/[0.09] tracking-tight">
          {parseInline(trimmed.slice(2))}
        </h2>
      );
      i += 1;
      continue;
    }

    const numMatch = trimmed.match(/^(\d+)\.\s+(.*)$/);
    if (numMatch) {
      blocks.push(
        <div key={`ol-${i}`} className="flex items-start gap-2 ml-1 py-0.5">
          <span className="text-[11px] font-mono text-zinc-400 bg-white/[0.05] border border-white/[0.08] rounded px-1.5 py-0.2 shrink-0 mt-0.5">
            {numMatch[1]}
          </span>
          <div className="flex-1 text-zinc-300">{parseInline(numMatch[2])}</div>
        </div>
      );
      i += 1;
      continue;
    }

    if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      blocks.push(
        <div key={`ul-${i}`} className="flex items-start gap-2 ml-1">
          <span className="text-zinc-500 select-none mt-0.5">&bull;</span>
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
    <div className="space-y-1 text-zinc-300 leading-relaxed text-[13px] break-words">
      {blocks}
    </div>
  );
}
