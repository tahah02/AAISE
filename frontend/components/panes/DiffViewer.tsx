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
      <pre className="font-mono text-[11px] text-zinc-300 p-3 rounded-lg bg-[#0b0c0f] border border-white/[0.07] overflow-x-auto whitespace-pre-wrap leading-relaxed">
        {codeDiff}
      </pre>
    );
  }

  return (
    <div className="h-full flex flex-col items-center justify-center text-center p-6 text-zinc-500 text-[11.5px]">
      <GitBranch className="h-7 w-7 text-zinc-600 mb-2" />
      No code diff available yet.<br />
      {availableBranches.length > 0
        ? "When changes are committed against the base branch, diffs will appear here."
        : "No Git repository is initialized for this project."}
    </div>
  );
};
