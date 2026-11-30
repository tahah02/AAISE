"use client";

import React from "react";
import {
  Boxes,
  FolderGit2,
  Users,
  Play,
  FileCode2,
  GitBranch,
  Activity,
  Settings as SettingsIcon,
} from "lucide-react";

interface ActivityBarProps {
  activeNavView: "projects" | "agents" | "runs" | "artifacts" | "git" | "analytics";
  setActiveNavView: (view: "projects" | "agents" | "runs" | "artifacts" | "git" | "analytics") => void;
  activeTab: "diff" | "artifacts" | "security" | "telemetry" | "tests";
  setActiveTab: (tab: "diff" | "artifacts" | "security" | "telemetry" | "tests") => void;
  currentRunId: string | null;
  streamStatus: string;
  showAnalyticsModal: boolean;
  onOpenAnalytics: () => void;
  onOpenConfig: () => void;
}

export const ActivityBar: React.FC<ActivityBarProps> = ({
  activeNavView,
  setActiveNavView,
  activeTab,
  setActiveTab,
  currentRunId,
  streamStatus,
  showAnalyticsModal,
  onOpenAnalytics,
  onOpenConfig,
}) => {
  return (
    <aside className="w-14 shrink-0 flex flex-col items-center py-3 border-r border-slate-800/80 bg-[#0a0d14] justify-between z-20">
      <div className="flex flex-col items-center gap-5 w-full">
        {/* Brand / Logo */}
        <div className="h-9 w-9 rounded-xl bg-gradient-to-tr from-cyan-600 to-blue-500 flex items-center justify-center text-white shadow-lg shadow-cyan-500/20 cursor-pointer">
          <Boxes className="h-5 w-5" />
        </div>

        <nav className="flex flex-col items-center gap-2 w-full px-2">
          {/* 1. Home / Projects View */}
          <button
            onClick={() => setActiveNavView("projects")}
            title="Workspace & Projects"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              activeNavView === "projects"
                ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <FolderGit2 className="h-4 w-4" />
          </button>

          {/* 2. Agents / Topology Team View */}
          <button
            onClick={() => {
              setActiveNavView("agents");
              onOpenConfig();
            }}
            title="Multi-Agent Topology"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              activeNavView === "agents"
                ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <Users className="h-4 w-4" />
          </button>

          {/* 3. Workflows / Runs */}
          <button
            onClick={() => {
              setActiveNavView("runs");
              if (currentRunId) {
                alert(`Active Workflow Run: ${currentRunId}\nStatus: ${streamStatus}`);
              } else {
                alert("No active workflow run. Type your software requirements in the chat to start one.");
              }
            }}
            title="Workflow Executions"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              activeNavView === "runs"
                ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <Play className="h-4 w-4" />
          </button>

          {/* 4. Artifacts / Documents */}
          <button
            onClick={() => {
              setActiveNavView("artifacts");
              setActiveTab("artifacts");
            }}
            title="Project Artifacts & Technical Specs"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              activeNavView === "artifacts" || activeTab === "artifacts"
                ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <FileCode2 className="h-4 w-4" />
          </button>

          {/* 5. Git Branches / Commits */}
          <button
            onClick={() => {
              setActiveNavView("git");
              setActiveTab("diff");
            }}
            title="Git Branches & Code Diff"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              activeNavView === "git" || activeTab === "diff"
                ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <GitBranch className="h-4 w-4" />
          </button>

          {/* 6. Observability & Telemetry Portal */}
          <button
            onClick={() => {
              setActiveNavView("analytics");
              onOpenAnalytics();
            }}
            title="Observability & Telemetry Portal (SQLite Live)"
            className={`h-10 w-10 rounded-lg flex items-center justify-center transition ${
              showAnalyticsModal
                ? "bg-amber-600/20 text-amber-400 border border-amber-500/30"
                : "text-slate-400 hover:text-white hover:bg-slate-800/60"
            }`}
          >
            <Activity className="h-4 w-4 text-amber-400" />
          </button>
        </nav>
      </div>

      {/* Bottom Settings & User Avatar */}
      <div className="flex flex-col items-center gap-3">
        <button
          onClick={onOpenConfig}
          className="h-10 w-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-white hover:bg-slate-800/60 transition"
          title="Platform Settings"
        >
          <SettingsIcon className="h-4 w-4" />
        </button>

        <div className="h-7 w-7 rounded-full bg-slate-700 border border-slate-600 flex items-center justify-center text-xs font-semibold text-slate-300">
          TH
        </div>
      </div>
    </aside>
  );
};
