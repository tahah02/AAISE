"use client";

import React from "react";
import { Plus, Trash2, Wrench } from "lucide-react";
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
  canCreateProject?: boolean;
  canDeleteProject?: boolean;
  canConfigureAgents?: boolean;
}

export const ProjectSidebar: React.FC<ProjectSidebarProps> = ({
  projects,
  selectedProject,
  agentToggles,
  onSelectProject,
  onDeleteProject,
  onCreateProject,
  onOpenConfigModal,
  canCreateProject = true,
  canDeleteProject = true,
  canConfigureAgents = true,
}) => {
  const agents = [
    { id: "A1", name: "Doc Reviewer", active: true, note: "Active" },
    { id: "A2", name: "Mock Vendor", active: agentToggles.agent2, note: agentToggles.agent2 ? "ON" : "OFF" },
    { id: "A3", name: "Main Coder", active: true, note: "Active" },
    { id: "A4", name: "QA Engineer", active: agentToggles.agent4, note: agentToggles.agent4 ? "ON" : "OFF" },
    { id: "A5", name: "Security SAST", active: agentToggles.agent5, note: agentToggles.agent5 ? "ON" : "OFF" },
  ];

  return (
    <div className="w-full h-full flex flex-col bg-[#121317] overflow-hidden select-none">
      {/* Projects List */}
      <div className="flex-1 flex flex-col min-h-0 p-2.5">
        <div className="flex items-center justify-between px-1.5 mb-2 shrink-0">
          <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Projects
          </span>
          {canCreateProject && (
            <button
              type="button"
              onClick={onCreateProject}
              className="flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-md text-zinc-300 hover:text-white hover:bg-white/[0.07] transition cursor-pointer"
              title="Create New Project"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>New</span>
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto space-y-0.5 pr-0.5">
          {projects.length === 0 ? (
            <div className="p-4 text-center text-zinc-500 text-[11.5px] border border-dashed border-white/[0.08] rounded-lg">
              No projects yet.
            </div>
          ) : (
            projects.map((p) => {
              const isSelected = selectedProject?.id === p.id;
              return (
                <div
                  key={p.id}
                  onClick={() => onSelectProject(p)}
                  className={`group px-2 py-1.5 rounded-lg cursor-pointer transition flex items-center justify-between ${
                    isSelected
                      ? "bg-white/[0.08] text-white"
                      : "text-zinc-400 hover:text-zinc-200 hover:bg-white/[0.04]"
                  }`}
                >
                  <div className="min-w-0 pr-1">
                    <div className={`text-[12.5px] truncate ${isSelected ? "font-medium text-zinc-100" : "font-normal"}`}>
                      {p.name}
                    </div>
                    <div className="text-[10px] text-zinc-500 truncate mt-0.5">
                      {p.target_framework}
                    </div>
                  </div>

                  {canDeleteProject && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteProject(p.id, p.name);
                      }}
                      title={`Delete ${p.name}`}
                      className="opacity-0 group-hover:opacity-100 text-zinc-500 hover:text-rose-400 p-1 rounded hover:bg-white/[0.06] transition shrink-0 cursor-pointer"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Compact Agents Status Footer */}
      <div className="shrink-0 p-2.5 border-t border-white/[0.07]">
        <div className="flex items-center justify-between px-1.5 mb-1.5">
          <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
            Agents
          </span>
          {canConfigureAgents && (
            <button
              onClick={onOpenConfigModal}
              className="flex items-center gap-1 text-[11px] text-zinc-500 hover:text-zinc-200 transition cursor-pointer"
              title="Configure Agents"
            >
              <Wrench className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="space-y-0.5">
          {agents.map((ag) => (
            <div
              key={ag.id}
              onClick={onOpenConfigModal}
              className="flex items-center justify-between px-1.5 py-1 rounded-md hover:bg-white/[0.04] cursor-pointer transition text-[11.5px]"
            >
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    ag.active ? "bg-emerald-400" : "bg-zinc-600"
                  }`}
                />
                <span className="text-zinc-500 font-mono text-[10.5px]">{ag.id}</span>
                <span className={`truncate ${ag.active ? "text-zinc-300" : "text-zinc-500"}`}>
                  {ag.name}
                </span>
              </div>
              <span className={`text-[10px] font-mono ${ag.active ? "text-zinc-400" : "text-zinc-600"}`}>
                {ag.note}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
