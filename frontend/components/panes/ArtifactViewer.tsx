import React from "react";
import { FileCode2, FlaskConical } from "lucide-react";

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
  if (viewingFile) {
    return (
      <div className="flex flex-col h-full space-y-2 text-[11.5px]">
        <div className="flex items-center justify-between pb-2 border-b border-white/[0.07]">
          <button
            onClick={() => setViewingFile(null)}
            className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-white/[0.05] hover:bg-white/[0.09] text-zinc-200 font-medium transition cursor-pointer"
          >
            <span>&larr; Back</span>
          </button>
          <span className="font-mono text-zinc-300 truncate max-w-[200px]" title={viewingFile.path}>
            {viewingFile.path}
          </span>
          <button
            onClick={() => navigator.clipboard.writeText(viewingFile.content)}
            className="px-2 py-1 rounded-md bg-white/[0.05] hover:bg-white/[0.09] text-zinc-300 hover:text-zinc-100 transition cursor-pointer"
          >
            Copy
          </button>
        </div>
        <div className="flex-1 overflow-auto bg-[#0b0c0f] p-3 rounded-lg border border-white/[0.07]">
          <pre className="font-mono text-[11px] text-zinc-300 whitespace-pre-wrap select-text leading-relaxed">
            {viewingFile.content}
          </pre>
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
