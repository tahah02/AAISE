"use client";

import React from "react";

export function FormattedMessageText({ text }: { text: string }) {
  const lines = text.split("\n");

  const parseLine = (line: string) => {
    const parts = line.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
    return parts.map((part, i) => {
      if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
        return (
          <strong key={i} className="font-semibold text-white">
            {part.slice(2, -2)}
          </strong>
        );
      }
      if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
        return (
          <code key={i} className="bg-slate-800/90 text-cyan-300 px-1 py-0.5 rounded text-[11.5px] font-mono border border-slate-700/60">
            {part.slice(1, -1)}
          </code>
        );
      }
      return <span key={i}>{part}</span>;
    });
  };

  return (
    <div className="space-y-1 text-slate-200 leading-relaxed text-[13px] break-words">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) {
          return <div key={idx} className="h-1.5" />;
        }
        if (trimmed.startsWith("### ")) {
          return (
            <h4 key={idx} className="font-bold text-white text-[13.5px] mt-2 mb-1">
              {parseLine(trimmed.slice(4))}
            </h4>
          );
        }
        if (trimmed.startsWith("## ")) {
          return (
            <h3 key={idx} className="font-bold text-white text-[14px] mt-2.5 mb-1">
              {parseLine(trimmed.slice(3))}
            </h3>
          );
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return (
            <div key={idx} className="flex items-start gap-1.5 ml-1">
              <span className="text-slate-500 select-none">•</span>
              <div className="flex-1">{parseLine(trimmed.slice(2))}</div>
            </div>
          );
        }
        return <div key={idx}>{parseLine(line)}</div>;
      })}
    </div>
  );
}
