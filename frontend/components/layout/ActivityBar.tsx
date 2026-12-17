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
  const navBtnCls = (active: boolean) =>
    `relative h-9 w-9 rounded-lg flex items-center justify-center transition cursor-pointer ${
      active
        ? "bg-white/[0.09] text-white"
        : "text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04]"
    }`;

  return (
    <aside className="w-12 shrink-0 flex flex-col items-center py-2.5 border-r border-white/[0.07] bg-[#111216] justify-between z-20 select-none">
      <div className="flex flex-col items-center gap-4 w-full">
        <div
          className="h-8 w-8 rounded-lg bg-white/[0.08] border border-white/[0.1] flex items-center justify-center text-zinc-100 cursor-pointer hover:bg-white/[0.12] transition"
          title="AAISE Platform"
        >
          <Boxes className="h-4 w-4" />
        </div>

        <nav className="flex flex-col items-center gap-1 w-full px-1.5">
          <button
            onClick={() => setActiveNavView("projects")}
            title="Workspace & Projects"
            className={navBtnCls(activeNavView === "projects")}
          >
            <FolderGit2 className="h-4 w-4" />
          </button>

          <button
            onClick={() => {
              setActiveNavView("agents");
              onOpenConfig();
            }}
            title="Multi-Agent Topology"
            className={navBtnCls(activeNavView === "agents")}
          >
            <Users className="h-4 w-4" />
          </button>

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
            className={navBtnCls(activeNavView === "runs")}
          >
            <Play className="h-4 w-4" />
          </button>

          <button
            onClick={() => {
              setActiveNavView("artifacts");
              setActiveTab("artifacts");
            }}
            title="Project Artifacts & Technical Specs"
            className={navBtnCls(activeNavView === "artifacts" || activeTab === "artifacts")}
          >
            <FileCode2 className="h-4 w-4" />
          </button>

          <button
            onClick={() => {
              setActiveNavView("git");
              setActiveTab("diff");
            }}
            title="Git Branches & Code Diff"
            className={navBtnCls(activeNavView === "git" || activeTab === "diff")}
          >
            <GitBranch className="h-4 w-4" />
          </button>

          <button
            onClick={() => {
              setActiveNavView("analytics");
              onOpenAnalytics();
            }}
            title="Observability & Telemetry Portal"
            className={navBtnCls(showAnalyticsModal)}
          >
            <Activity className="h-4 w-4" />
          </button>
        </nav>
      </div>

      <div className="flex flex-col items-center gap-2.5">
        <button
          onClick={onOpenConfig}
          className="h-9 w-9 rounded-lg flex items-center justify-center text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.04] transition cursor-pointer"
          title="Platform Settings"
        >
          <SettingsIcon className="h-4 w-4" />
        </button>

        <div className="h-7 w-7 rounded-full bg-white/[0.08] border border-white/[0.1] flex items-center justify-center text-[11px] font-medium text-zinc-300">
          TH
        </div>
      </div>
    </aside>
  );
};
