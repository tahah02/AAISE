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
        <div className="flex items-center justify-between pb-2 border-b border-slate-800">
          <button
            onClick={() => setViewingFile(null)}
            className="flex items-center gap-1.5 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-cyan-400 font-medium transition"
          >
            <span>← Back to List</span>
          </button>
          <span className="font-mono text-slate-300 truncate max-w-[200px]" title={viewingFile.path}>
            {viewingFile.path}
          </span>
          <button
            onClick={() => navigator.clipboard.writeText(viewingFile.content)}
            className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition"
          >
            Copy
          </button>
        </div>
        <div className="flex-1 overflow-auto bg-[#0a0d14] p-3 rounded-lg border border-slate-800">
          <pre className="font-mono text-[11px] text-slate-300 whitespace-pre-wrap select-text leading-relaxed">
            {viewingFile.content}
          </pre>
        </div>
      </div>
    );
  }

  if (artifacts.length === 0) {
    return (
      <div className="h-full flex flex-col items-center justify-center text-center p-6 text-slate-500 text-[11.5px]">
        <FileCode2 className="h-8 w-8 text-slate-600 mb-2" />
        No project artifacts generated yet.<br />
        Artifacts will appear here when Agent 1 generates specifications or Agent 3 creates code.
      </div>
    );
  }

  return (
    <div className="space-y-2 text-[11.5px]">
      <div className="text-[10px] text-slate-400 px-1 pb-1">
        Click any specification or code file to inspect its content:
      </div>
      {artifacts.map((art) => (
        <button
          key={art.id}
          type="button"
          onClick={() => handleOpenArtifact(art.file_path)}
          className="w-full text-left flex items-center justify-between p-2.5 rounded-lg bg-[#101422] hover:bg-[#161c30] border border-cyan-500/30 hover:border-cyan-400 transition cursor-pointer group"
        >
          <div className="flex items-center gap-2 overflow-hidden">
            {art.file_path.includes("TEST") ? (
              <FlaskConical className="h-4 w-4 text-purple-400 shrink-0" />
            ) : (
              <FileCode2 className="h-4 w-4 text-cyan-400 shrink-0" />
            )}
            <span className="font-mono text-slate-200 group-hover:text-cyan-300 truncate font-medium">
              {art.file_path}
            </span>
          </div>
          <span className="text-[10px] text-emerald-400 font-medium shrink-0 ml-2 group-hover:underline">
            View ↗
          </span>
        </button>
      ))}
    </div>
  );
};
