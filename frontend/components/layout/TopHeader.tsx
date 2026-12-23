"use client";

import React, { useState } from "react";
import {
  FolderGit2,
  ChevronDown,
  Check,
  Plus,
  Settings as SettingsIcon,
  Activity,
  ExternalLink,
  Square,
  Play,
  Loader2,
  PanelLeft,
  PanelRight,
  LogOut,
  User as UserIcon,
  Users,
} from "lucide-react";
import { AuthUser, ProjectItem } from "@/lib/api";

interface TopHeaderProps {
  projects: ProjectItem[];
  selectedProject: ProjectItem | null;
  onSelectProject: (p: ProjectItem) => void;
  onCreateProject: () => void;
  onOpenConfigModal: () => void;
  onOpenAnalyticsModal: () => void;
  quickTelemetry: { tokens: { total: number } } | null;
  isRunning: boolean;
  runningPort: number | null;
  runningUrl: string | null;
  mockRunningPort?: number | null;
  mockRunningUrl?: string | null;
  isStartingRun: boolean;
  onRunProject: () => void;
  onStopProject: () => void;
  showLeftSidebar?: boolean;
  onToggleLeftSidebar?: () => void;
  showRightPanel?: boolean;
  onToggleRightPanel?: () => void;
  authEnabled?: boolean;
  currentUser?: AuthUser | null;
  onSignOut?: () => void;
  onOpenTeamModal?: () => void;
  canCreateProject?: boolean;
  canConfigureAgents?: boolean;
}

export const TopHeader: React.FC<TopHeaderProps> = ({
  projects,
  selectedProject,
  onSelectProject,
  onCreateProject,
  onOpenConfigModal,
  onOpenAnalyticsModal,
  quickTelemetry,
  isRunning,
  runningPort,
  runningUrl,
  mockRunningPort,
  mockRunningUrl,
  isStartingRun,
  onRunProject,
  onStopProject,
  showLeftSidebar = true,
  onToggleLeftSidebar,
  showRightPanel = true,
  onToggleRightPanel,
  authEnabled = false,
  currentUser = null,
  onSignOut,
  onOpenTeamModal,
  canCreateProject = true,
  canConfigureAgents = true,
}) => {
  const [showProjectMenu, setShowProjectMenu] = useState(false);

  return (
    <header className="h-11 shrink-0 border-b border-white/[0.07] bg-[#111216] flex items-center justify-between px-3 select-none">
      <div className="flex items-center gap-2.5 min-w-0">
        {onToggleLeftSidebar && (
          <button
            type="button"
            onClick={onToggleLeftSidebar}
            title={showLeftSidebar ? "Hide Left Sidebar" : "Show Left Sidebar"}
            className={`p-1.5 rounded-md transition cursor-pointer ${
              showLeftSidebar
                ? "text-zinc-300 hover:bg-white/[0.06]"
                : "text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.05]"
            }`}
          >
            <PanelLeft className="h-4 w-4" />
          </button>
        )}

        <div className="flex items-center gap-2">
          <span className="font-semibold text-zinc-100 text-[13px] tracking-tight">AAISE</span>
          <span className="text-zinc-700 text-[12px]">/</span>
        </div>

        {/* Project Selector */}
        <div className="relative">
          <button
            type="button"
            onClick={() => setShowProjectMenu((p) => !p)}
            className="flex items-center gap-1.5 px-2 py-1 rounded-md hover:bg-white/[0.06] text-zinc-200 transition text-[12.5px] cursor-pointer"
          >
            <FolderGit2 className="h-3.5 w-3.5 text-zinc-400" />
            <span className="font-medium truncate max-w-[180px]">
              {selectedProject ? selectedProject.name : "Select Project"}
            </span>
            <ChevronDown className="h-3 w-3 text-zinc-500" />
          </button>

          {showProjectMenu && (
            <div className="absolute top-full left-0 mt-1 w-60 bg-[#16181d] border border-white/[0.1] rounded-xl shadow-2xl p-1.5 z-50">
              <div className="px-2 py-1 text-[10px] uppercase tracking-wider font-medium text-zinc-500 mb-1">
                Projects
              </div>

              <div className="max-h-64 overflow-y-auto space-y-0.5">
                {projects.length === 0 ? (
                  <div className="p-2 text-center text-zinc-500 text-[11px]">No projects yet</div>
                ) : (
                  projects.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => {
                        onSelectProject(p);
                        setShowProjectMenu(false);
                      }}
                      className={`w-full flex items-center justify-between px-2 py-1.5 rounded-lg text-left text-[12px] transition cursor-pointer ${
                        selectedProject?.id === p.id
                          ? "bg-white/[0.09] text-white"
                          : "hover:bg-white/[0.05] text-zinc-300"
                      }`}
                    >
                      <span className="truncate">{p.name}</span>
                      {selectedProject?.id === p.id && <Check className="h-3.5 w-3.5 text-zinc-200 shrink-0" />}
                    </button>
                  ))
                )}
              </div>

              {canCreateProject && (
                <button
                  type="button"
                  onClick={() => {
                    onCreateProject();
                    setShowProjectMenu(false);
                  }}
                  className="w-full mt-1.5 pt-1.5 border-t border-white/[0.07] flex items-center gap-1.5 px-2 py-1.5 rounded-lg text-[11.5px] text-zinc-300 hover:text-white hover:bg-white/[0.06] transition cursor-pointer"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>New Project</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Right Toolbar */}
      <div className="flex items-center gap-1.5">
        {canConfigureAgents && (
          <button
            onClick={onOpenConfigModal}
            className="flex items-center gap-1.5 px-2.5 py-1 rounded-md text-zinc-300 hover:text-white hover:bg-white/[0.06] text-[11.5px] font-medium transition cursor-pointer"
            title="Configure Agents & Models"
          >
            <SettingsIcon className="h-3.5 w-3.5 text-zinc-400" />
            <span className="hidden sm:inline">Configure</span>
          </button>
        )}

        <button
          onClick={onOpenAnalyticsModal}
          className="flex items-center gap-1.5 px-2.5 py-1 rounded-md text-zinc-300 hover:text-white hover:bg-white/[0.06] text-[11.5px] font-medium transition cursor-pointer"
          title="Telemetry & QA Analytics"
        >
          <Activity className="h-3.5 w-3.5 text-zinc-400" />
          <span className="hidden md:inline">Telemetry</span>
          {quickTelemetry && (
            <span className="font-mono text-[10.5px] text-zinc-400 bg-white/[0.05] px-1.5 py-0.5 rounded">
              {quickTelemetry.tokens.total.toLocaleString()}
            </span>
          )}
        </button>

        {selectedProject && (
          <div className="flex items-center gap-1.5 ml-1">
            {isRunning ? (
              <div className="flex items-center gap-1.5 bg-emerald-500/10 border border-emerald-500/25 px-2 py-0.5 rounded-md">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                {(runningPort || runningUrl) && (
                  <a
                    href={runningUrl || `http://localhost:${runningPort}`}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1 text-[11px] font-medium text-emerald-300 hover:text-emerald-100 transition"
                    title={`Open Channel App: ${runningUrl || `http://localhost:${runningPort}`}`}
                  >
                    <span>:{runningPort || "Live"}</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                {(mockRunningPort || mockRunningUrl) && (
                  <a
                    href={mockRunningUrl || `http://localhost:${mockRunningPort}`}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1 text-[11px] font-medium text-zinc-300 hover:text-white transition pl-1 border-l border-white/10"
                    title={`Open Mock Vendor: ${mockRunningUrl || `http://localhost:${mockRunningPort}`}`}
                  >
                    <span>Mock :{mockRunningPort || "Live"}</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                )}
                <button
                  type="button"
                  onClick={onStopProject}
                  className="ml-0.5 text-zinc-400 hover:text-rose-400 transition p-0.5 rounded cursor-pointer"
                  title="Stop Project"
                >
                  <Square className="h-3 w-3 fill-current" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={onRunProject}
                disabled={isStartingRun}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white/[0.09] hover:bg-white/[0.15] text-zinc-100 text-[11.5px] font-medium transition disabled:opacity-40 cursor-pointer"
                title="Run Project Service"
              >
                {isStartingRun ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Play className="h-3 w-3 fill-current text-emerald-400" />
                )}
                <span>{isStartingRun ? "Starting..." : "Run"}</span>
              </button>
            )}
          </div>
        )}

        {authEnabled && currentUser && (
          <div className="flex items-center gap-1.5 ml-1 pl-2 border-l border-white/[0.08]">
            {onOpenTeamModal && canCreateProject && (
              <button
                type="button"
                onClick={onOpenTeamModal}
                title="Manage Team Users & Project Members"
                className="flex items-center gap-1 px-2 py-1 rounded-md text-zinc-300 hover:text-white hover:bg-white/[0.06] text-[11.5px] font-medium transition cursor-pointer"
              >
                <Users className="h-3.5 w-3.5 text-zinc-400" />
                <span className="hidden lg:inline">Team</span>
              </button>
            )}
            <div className="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-white/[0.04] border border-white/[0.07] text-[11px]">
              <UserIcon className="h-3 w-3 text-zinc-400" />
              <span className="text-zinc-200 font-medium max-w-[100px] truncate">{currentUser.username}</span>
              <span className="px-1.5 py-0.2 rounded bg-white/[0.08] text-zinc-300 font-mono text-[9.5px]">
                {currentUser.role}
              </span>
            </div>
            {onSignOut && (
              <button
                type="button"
                onClick={onSignOut}
                title="Sign Out"
                className="p-1.5 rounded-md text-zinc-400 hover:text-rose-300 hover:bg-white/[0.06] transition cursor-pointer"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}

        {onToggleRightPanel && (
          <>
            <div className="h-4 w-[1px] bg-white/[0.08] mx-1" />
            <button
              type="button"
              onClick={onToggleRightPanel}
              title={showRightPanel ? "Hide Right Inspector" : "Show Right Inspector"}
              className={`p-1.5 rounded-md transition cursor-pointer ${
                showRightPanel
                  ? "text-zinc-300 hover:bg-white/[0.06]"
                  : "text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.05]"
              }`}
            >
              <PanelRight className="h-4 w-4" />
            </button>
          </>
        )}
      </div>
    </header>
  );
};
