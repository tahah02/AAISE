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
  Search,
  Bell,
} from "lucide-react";
import { ProjectItem } from "@/lib/api";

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
}) => {
  const [showProjectMenu, setShowProjectMenu] = useState(false);

  return (
    <header className="h-14 shrink-0 border-b border-slate-800/80 bg-[#0a0d14] flex items-center justify-between px-4">
      <div className="flex items-center gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="font-semibold text-slate-100 text-[14px] tracking-tight">AAISE Platform</span>
            <span className="text-[11px] text-slate-500 font-normal hidden sm:inline">Autonomous AI Software Engineer</span>
          </div>
        </div>

        <div className="h-4 w-[1px] bg-slate-800 mx-1" />

        {/* Project Selector Badge & Dropdown */}
        <div className="relative">
          <button
            type="button"
            onClick={() => setShowProjectMenu((p) => !p)}
            className="flex items-center gap-2 px-2.5 py-1 rounded-md bg-[#131926] border border-slate-700/80 hover:border-slate-600 text-slate-200 transition text-[12px]"
          >
            <FolderGit2 className="h-3.5 w-3.5 text-cyan-400" />
            <span>
              Project / <span className="font-medium text-white">{selectedProject ? selectedProject.name : "No Project Selected"}</span>
            </span>
            <ChevronDown className="h-3 w-3 text-slate-400 ml-0.5" />
          </button>

          {showProjectMenu && (
            <div className="absolute top-full left-0 mt-1.5 w-60 bg-[#0e121d] border border-slate-700 rounded-xl shadow-2xl p-1.5 z-50 animate-in fade-in duration-150">
              <div className="px-2 py-1 text-[10px] uppercase font-semibold text-slate-500 border-b border-slate-800 mb-1">
                Select Project
              </div>

              {projects.length === 0 ? (
                <div className="p-2 text-center text-slate-500 text-[11px]">No projects yet</div>
              ) : (
                projects.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      onSelectProject(p);
                      setShowProjectMenu(false);
                    }}
                    className={`w-full flex items-center justify-between p-2 rounded-lg text-left text-[12px] transition ${
                      selectedProject?.id === p.id
                        ? "bg-blue-600/20 text-cyan-400 border border-cyan-500/30"
                        : "hover:bg-slate-800/60 text-slate-300"
                    }`}
                  >
                    <span className="font-medium truncate">{p.name}</span>
                    {selectedProject?.id === p.id && <Check className="h-3 w-3 text-cyan-400" />}
                  </button>
                ))
              )}

              <button
                type="button"
                onClick={() => {
                  onCreateProject();
                  setShowProjectMenu(false);
                }}
                className="w-full mt-1 flex items-center gap-1.5 p-1.5 rounded-lg text-[11.5px] text-cyan-400 hover:bg-cyan-950/40 border border-dashed border-cyan-500/30"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Create New Project</span>
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Header Actions */}
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            onClick={onOpenConfigModal}
            className="flex items-center gap-1 px-2.5 py-0.5 rounded-lg bg-[#141b2a] border border-cyan-500/30 text-cyan-300 hover:bg-cyan-950/50 text-[11px] font-medium transition"
          >
            <SettingsIcon className="h-3 w-3" />
            Configure
          </button>

          <button
            onClick={onOpenAnalyticsModal}
            className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-lg bg-[#141b2a] border border-amber-500/40 text-amber-300 hover:bg-amber-950/40 text-[11px] font-medium transition shadow-sm"
            title="AAISE Observability & Telemetry Portal (Live SQLite)"
          >
            <Activity className="h-3 w-3 text-amber-400" />
            <span>Telemetry & QA</span>
            {quickTelemetry && (
              <span className="font-mono text-[10px] text-slate-300 bg-amber-500/10 px-1.5 py-0.2 rounded border border-amber-500/20">
                {quickTelemetry.tokens.total.toLocaleString()} toks
              </span>
            )}
          </button>

          {/* Live Project Runner Controls */}
          {selectedProject && (
            <div className="flex items-center gap-1.5 ml-1">
              {isRunning ? (
                <div className="flex items-center gap-1.5 bg-emerald-950/70 border border-emerald-500/40 px-2 py-0.5 rounded-lg shadow-sm shadow-emerald-950">
                  <span className="relative flex h-2 w-2">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                  </span>
                  {(runningPort || runningUrl) && (
                    <a
                      href={runningUrl || `http://localhost:${runningPort}`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 text-[11px] font-medium text-emerald-300 hover:text-emerald-100 transition px-1 py-0.5 hover:bg-emerald-900/40 rounded"
                      title={`Open Channel App Swagger: ${runningUrl || `http://localhost:${runningPort}`}`}
                    >
                      <span>Channel :{runningPort || "Active"}</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                  {(mockRunningPort || mockRunningUrl) && (
                    <a
                      href={mockRunningUrl || `http://localhost:${mockRunningPort}`}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 text-[11px] font-medium text-cyan-300 hover:text-cyan-100 transition px-1 py-0.5 bg-cyan-950/60 border border-cyan-500/30 hover:bg-cyan-900/50 rounded"
                      title={`Open Mock Vendor Swagger: ${mockRunningUrl || `http://localhost:${mockRunningPort}`}`}
                    >
                      <span>Mock :{mockRunningPort || "Active"}</span>
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                  {!runningPort && !runningUrl && !mockRunningPort && !mockRunningUrl && (
                    <span className="text-[11px] font-medium text-emerald-300">Active</span>
                  )}
                  <button
                    type="button"
                    onClick={onStopProject}
                    className="ml-0.5 text-rose-400 hover:text-rose-200 transition p-0.5 hover:bg-rose-950/60 rounded"
                    title="Stop All Project Services"
                  >
                    <Square className="h-3 w-3 fill-rose-400" />
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={onRunProject}
                  disabled={isStartingRun}
                  className="flex items-center gap-1 px-2.5 py-0.5 rounded-lg bg-emerald-950/70 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-900/60 hover:border-emerald-400/60 text-[11px] font-medium transition shadow-sm shadow-emerald-950 disabled:opacity-50"
                  title="Run / Start Project Service"
                >
                  {isStartingRun ? (
                    <Loader2 className="h-3 w-3 animate-spin text-emerald-300" />
                  ) : (
                    <Play className="h-3 w-3 fill-emerald-300" />
                  )}
                  <span>{isStartingRun ? "Starting..." : "Run Project"}</span>
                </button>
              )}
            </div>
          )}
        </div>

        <div className="h-4 w-[1px] bg-slate-800 mx-1" />

        <div className="relative flex items-center">
          <Search className="h-3.5 w-3.5 text-slate-500 absolute left-2.5 pointer-events-none" />
          <input
            type="text"
            placeholder="Search..."
            className="bg-[#101522] border border-slate-800 rounded-lg pl-8 pr-3 py-1 text-[12px] text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500/50 w-36 transition"
          />
        </div>

        <button className="relative p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/60 transition">
          <Bell className="h-4 w-4" />
          <span className="absolute top-1 right-1 h-2 w-2 rounded-full bg-rose-500 ring-2 ring-[#0a0d14]" />
        </button>

        <div className="h-7 w-7 rounded-full bg-gradient-to-tr from-cyan-600 to-indigo-600 text-white font-semibold text-[11px] flex items-center justify-center border border-cyan-400/30">
          TH
        </div>
      </div>
    </header>
  );
};
