"use client";

import React, { useState } from "react";
import { Check, Code2, Copy, Eye, FileCode2, FileText, FlaskConical } from "lucide-react";
import { FormattedMessageText } from "../chat/FormattedMessageText";

interface ViewingFile {
  path: string;
  content: string;
}

interface ArtifactItem {
  id: string;
  file_path: string;
}

interface ArtifactViewerProps {
  viewingFile: ViewingFile | null;
  setViewingFile: (file: ViewingFile | null) => void;
  artifacts: ArtifactItem[];
  handleOpenArtifact: (filePath: string) => void;
}

export const ArtifactViewer: React.FC<ArtifactViewerProps> = ({
  viewingFile,
  setViewingFile,
  artifacts,
  handleOpenArtifact,
}) => {
  const [viewMode, setViewMode] = useState<"preview" | "raw">("preview");
  const [copied, setCopied] = useState(false);

  if (viewingFile) {
    const isMarkdown = viewingFile.path.toLowerCase().endsWith(".md");
    const showPreview = isMarkdown && viewMode === "preview";

    const handleCopy = () => {
      navigator.clipboard.writeText(viewingFile.content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    };

    return (
      <div className="flex flex-col h-full space-y-2 text-[11.5px]">
        <div className="flex items-center justify-between gap-2 pb-2 border-b border-white/[0.07]">
          <button
            onClick={() => setViewingFile(null)}
            className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-white/[0.05] hover:bg-white/[0.09] text-zinc-200 font-medium transition cursor-pointer shrink-0"
          >
            <span>&larr; Back</span>
          </button>
          <span className="font-mono text-zinc-300 truncate flex-1 text-center" title={viewingFile.path}>
            {viewingFile.path}
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            {isMarkdown && (
              <div className="flex items-center rounded-md bg-white/[0.04] border border-white/[0.08] p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode("preview")}
                  className={`flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] font-medium transition cursor-pointer ${
                    viewMode === "preview"
                      ? "bg-white/[0.12] text-zinc-100"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Eye className="h-3 w-3" />
                  Preview
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("raw")}
                  className={`flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] font-medium transition cursor-pointer ${
                    viewMode === "raw"
                      ? "bg-white/[0.12] text-zinc-100"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Code2 className="h-3 w-3" />
                  Raw
                </button>
              </div>
            )}
            <button
              onClick={handleCopy}
              className="flex items-center gap-1 px-2 py-1 rounded-md bg-white/[0.05] hover:bg-white/[0.09] text-zinc-300 hover:text-zinc-100 transition cursor-pointer"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-emerald-400" />
                  <span className="text-emerald-300">Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  <span>Copy</span>
                </>
              )}
            </button>
          </div>
        </div>
        <div className="flex-1 overflow-auto bg-[#0b0c0f] p-4 rounded-lg border border-white/[0.07]">
          {showPreview ? (
            <div className="max-w-none select-text">
              <FormattedMessageText text={viewingFile.content} />
            </div>
          ) : (
            <pre className="font-mono text-[11px] text-zinc-300 whitespace-pre-wrap select-text leading-relaxed">
              {viewingFile.content}
            </pre>
          )}
        </div>
      </div>
    );
  }

  if (artifacts.length === 0) {
    return (
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-zinc-500 text-[11.5px]">
        <FileCode2 className="h-7 w-7 text-zinc-600 mb-2" />
        No project artifacts generated yet.<br />
        Artifacts will appear here when Agent 1 generates specifications or Agent 3 creates code.
      </div>
    );
  }

  return (
    <div className="space-y-1.5 text-[11.5px]">
      <div className="text-[10.5px] text-zinc-500 px-1 pb-1">
        Click any specification or code file to inspect:
      </div>
      {artifacts.map((art) => (
        <button
          key={art.id}
          type="button"
          onClick={() => handleOpenArtifact(art.file_path)}
          className="w-full text-left flex items-center justify-between px-2.5 py-2 rounded-lg bg-white/[0.02] hover:bg-white/[0.06] border border-white/[0.07] hover:border-white/[0.15] transition cursor-pointer group"
        >
          <div className="flex items-center gap-2 overflow-hidden">
            {art.file_path.includes("TEST") ? (
              <FlaskConical className="h-3.5 w-3.5 text-purple-400 shrink-0" />
            ) : art.file_path.toLowerCase().endsWith(".md") ? (
              <FileText className="h-3.5 w-3.5 text-sky-400 shrink-0" />
            ) : (
              <FileCode2 className="h-3.5 w-3.5 text-zinc-400 group-hover:text-zinc-200 shrink-0" />
            )}
            <span className="font-mono text-zinc-300 group-hover:text-zinc-100 truncate">
              {art.file_path}
            </span>
          </div>
          <span className="text-[10px] text-zinc-500 group-hover:text-zinc-200 font-medium shrink-0 ml-2">
            Open
          </span>
        </button>
      ))}
    </div>
  );
};
