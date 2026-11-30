import React from "react";
import { GitBranch } from "lucide-react";

interface DiffViewerProps {
  codeDiff: string | null;
  availableBranches: string[];
}

export const DiffViewer: React.FC<DiffViewerProps> = ({
  codeDiff,
  availableBranches,
}) => {
  if (codeDiff) {
    return (
      <pre className="font-mono text-[11px] text-slate-300 p-2.5 rounded-lg bg-[#0c101b] border border-slate-800 overflow-x-auto whitespace-pre-wrap leading-relaxed">
        {codeDiff}
      </pre>
    );
  }

  return (
    <div className="h-full flex flex-col items-center justify-center text-center p-6 text-slate-500 text-[11.5px]">
      <GitBranch className="h-8 w-8 text-slate-600 mb-2" />
      No code diff available yet.<br />
      {availableBranches.length > 0
        ? "When changes are committed against the base branch, diffs will appear here."
        : "No Git repository is initialized for this project."}
    </div>
  );
};
