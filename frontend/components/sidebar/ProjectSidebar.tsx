"use client";

import React from "react";
import {
  Plus,
  FolderGit2,
  Trash2,
  Wrench,
  FileCode2,
  CheckCircle2,
  Boxes,
  Code2,
  FlaskConical,
  ShieldCheck,
} from "lucide-react";
import { ProjectItem } from "@/lib/api";

interface ProjectSidebarProps {
  projects: ProjectItem[];
  selectedProject: ProjectItem | null;
  agentToggles: {
    agent2: boolean;
    agent4: boolean;
    agent5: boolean;
  };
  onSelectProject: (p: ProjectItem) => void;
  onDeleteProject: (projectId: string, projectName: string) => void;
  onCreateProject: () => void;
  onOpenConfigModal: () => void;
}

export const ProjectSidebar: React.FC<ProjectSidebarProps> = ({
  projects,
  selectedProject,
  agentToggles,
  onSelectProject,
  onDeleteProject,
  onCreateProject,
  onOpenConfigModal,
}) => {
  return (
    <div className="w-64 shrink-0 flex flex-col bg-[#0b0e17] overflow-y-auto">
      {/* Projects Section */}
      <div className="p-3 border-b border-slate-800/60">
        <div className="flex items-center justify-between mb-2">
          <span className="font-semibold text-slate-300 text-[12px]">Projects</span>
          <button
            onClick={onCreateProject}
            className="flex items-center gap-1 text-[11px] px-2 py-0.5 rounded bg-blue-600/20 text-cyan-400 border border-cyan-500/30 hover:bg-blue-600/30 transition"
          >
            <Plus className="h-3 w-3" />
            New Project
          </button>
        </div>

        {projects.length === 0 ? (
          <div className="p-4 text-center text-slate-500 text-[11px] border border-dashed border-slate-800 rounded-lg">
            No projects yet.<br />Start by describing your requirements below.
          </div>
        ) : (
          <div className="space-y-1">
            {projects.map((p) => (
              <div
                key={p.id}
                onClick={() => onSelectProject(p)}
                className={`group p-2 rounded-lg cursor-pointer transition flex items-center justify-between ${
                  selectedProject?.id === p.id
                    ? "bg-blue-950/40 border border-blue-500/40"
                    : "hover:bg-slate-800/40 border border-transparent"
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  <div className="h-6 w-6 rounded bg-blue-500/20 border border-blue-500/40 flex items-center justify-center text-blue-400 shrink-0">
                    <FolderGit2 className="h-3.5 w-3.5" />
                  </div>
                  <div className="min-w-0">
                    <div className="font-medium text-white text-[12px] truncate">{p.name}</div>
                    <div className="text-[10px] text-slate-400 truncate">{p.target_framework}</div>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteProject(p.id, p.name);
                  }}
                  title={`Delete project ${p.name}`}
                  className="text-rose-400 hover:text-rose-300 p-1 rounded hover:bg-rose-500/20 transition shrink-0 ml-1"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* AI Agents Status */}
      <div className="p-3 border-b border-slate-800/60">
        <div className="flex items-center justify-between mb-2">
          <span className="font-semibold text-slate-300 text-[12px]">AI Agents</span>
          <button
            onClick={onOpenConfigModal}
            className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-cyan-400 transition"
          >
            <Wrench className="h-3 w-3" />
            Configure
          </button>
        </div>

        <div className="space-y-1.5 text-[11.5px]">
          {/* Agent 1 */}
          <div className="flex items-center justify-between p-1.5 rounded-md hover:bg-slate-800/30">
            <div className="flex items-center gap-2">
              <div className="h-6 w-6 rounded bg-emerald-950/80 border border-emerald-500 flex items-center justify-center text-emerald-400">
                <FileCode2 className="h-3.5 w-3.5" />
              </div>
              <div>
                <div className="font-medium text-white text-[11px]">
                  Agent 1 <span className="text-slate-400 font-normal">Doc Reviewer</span>
                </div>
                <div className="text-[10px] text-emerald-400">Mandatory (Active)</div>
              </div>
            </div>
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
          </div>

          {/* Agent 2 */}
          <div className="flex items-center justify-between p-1.5 rounded-md hover:bg-slate-800/30">
            <div className="flex items-center gap-2">
              <div className="h-6 w-6 rounded bg-cyan-950/80 border border-cyan-500 flex items-center justify-center text-cyan-400">
                <Boxes className="h-3.5 w-3.5" />
              </div>
              <div>
                <div className="font-medium text-white text-[11px]">
                  Agent 2 <span className="text-slate-400 font-normal">Mock Dev</span>
                </div>
                <div className="text-[10px] text-cyan-400">
                  {agentToggles.agent2 ? "Enabled" : "Disabled (Standalone)"}
                </div>
              </div>
            </div>
            <span className={`text-[10px] ${agentToggles.agent2 ? "text-cyan-400" : "text-slate-500"}`}>
              {agentToggles.agent2 ? "ON" : "OFF"}
            </span>
          </div>

          {/* Agent 3 */}
          <div className="flex items-center justify-between p-1.5 rounded-md hover:bg-slate-800/30">
            <div className="flex items-center gap-2">
              <div className="h-6 w-6 rounded bg-blue-600/20 border border-blue-500 flex items-center justify-center text-blue-400">
                <Code2 className="h-3.5 w-3.5" />
              </div>
              <div>
                <div className="font-medium text-white text-[11px]">
                  Agent 3 <span className="text-slate-400 font-normal">Main Coder</span>
                </div>
                <div className="text-[10px] text-blue-400">Mandatory (Active)</div>
              </div>
            </div>
            <CheckCircle2 className="h-3.5 w-3.5 text-blue-400" />
          </div>

          {/* Agent 4 */}
          <div className="flex items-center justify-between p-1.5 rounded-md hover:bg-slate-800/30">
            <div className="flex items-center gap-2">
              <div className="h-6 w-6 rounded bg-purple-950/60 border border-purple-600/40 flex items-center justify-center text-purple-400">
                <FlaskConical className="h-3.5 w-3.5" />
              </div>
              <div>
                <div className="font-medium text-slate-300 text-[11px]">
                  Agent 4 <span className="text-slate-400 font-normal">QA Testing</span>
                </div>
                <div className="text-[10px] text-purple-400">
                  {agentToggles.agent4 ? "Enabled" : "Skipped"}
                </div>
              </div>
            </div>
            <span className={`text-[10px] ${agentToggles.agent4 ? "text-purple-400" : "text-slate-500"}`}>
              {agentToggles.agent4 ? "ON" : "OFF"}
            </span>
          </div>

          {/* Agent 5 */}
          <div className="flex items-center justify-between p-1.5 rounded-md hover:bg-slate-800/30">
            <div className="flex items-center gap-2">
              <div className="h-6 w-6 rounded bg-amber-950/60 border border-amber-600/40 flex items-center justify-center text-amber-400">
                <ShieldCheck className="h-3.5 w-3.5" />
              </div>
              <div>
                <div className="font-medium text-slate-300 text-[11px]">
                  Agent 5 <span className="text-slate-400 font-normal">Security SAST</span>
                </div>
                <div className="text-[10px] text-amber-400">
                  {agentToggles.agent5 ? "Enabled" : "Not Scanned"}
                </div>
              </div>
            </div>
            <span className={`text-[10px] ${agentToggles.agent5 ? "text-amber-400" : "text-slate-500"}`}>
              {agentToggles.agent5 ? "ON" : "OFF"}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
