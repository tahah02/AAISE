"use client";

import React from "react";
import { X, Bot, ShieldCheck, FlaskConical, Server, Cpu, Check, AlertCircle } from "lucide-react";

interface AgentConfigModalProps {
  isOpen: boolean;
  onClose: () => void;
  agentToggles: {
    agent1?: boolean;
    agent2: boolean;
    agent3?: boolean;
    agent4: boolean;
    agent5: boolean;
  };
  onSave: (newToggles: { agent1: boolean; agent2: boolean; agent3: boolean; agent4: boolean; agent5: boolean }) => void;
}

export function AgentConfigModal({
  isOpen,
  onClose,
  agentToggles,
  onSave,
}: AgentConfigModalProps) {
  const [toggles, setToggles] = React.useState({
    agent1: agentToggles.agent1 ?? true,
    agent2: agentToggles.agent2 ?? true,
    agent3: agentToggles.agent3 ?? true,
    agent4: agentToggles.agent4 ?? true,
    agent5: agentToggles.agent5 ?? true,
  });

  const [prevToggles, setPrevToggles] = React.useState(agentToggles);
  if (prevToggles !== agentToggles) {
    setPrevToggles(agentToggles);
    setToggles({
      agent1: agentToggles.agent1 ?? true,
      agent2: agentToggles.agent2 ?? true,
      agent3: agentToggles.agent3 ?? true,
      agent4: agentToggles.agent4 ?? true,
      agent5: agentToggles.agent5 ?? true,
    });
  }

  if (!isOpen) return null;

  const handleToggle = (key: "agent1" | "agent2" | "agent3" | "agent4" | "agent5") => {
    setToggles((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleSave = () => {
    onSave(toggles);
    onClose();
  };

  const agents = [
    {
      key: "agent1" as const,
      title: "Agent 1: Documentation Reviewer",
      tag: "CONFIGURABLE",
      desc: "Ingests requirements and creates technical specs & test specs",
      icon: Bot,
      iconCls: "text-emerald-400",
    },
    {
      key: "agent2" as const,
      title: "Agent 2: Mock Vendor API Developer",
      tag: "OPTIONAL",
      desc: "Simulates third-party vendor APIs in an isolated repository",
      icon: Server,
      iconCls: "text-cyan-400",
    },
    {
      key: "agent3" as const,
      title: "Agent 3: Main Coding Agent",
      tag: "CONFIGURABLE",
      desc: "Implements channel application business logic and unit tests",
      icon: Bot,
      iconCls: "text-sky-400",
    },
    {
      key: "agent4" as const,
      title: "Agent 4: Independent QA Engineer",
      tag: "OPTIONAL",
      desc: "Autonomous black-box contract testing; skips reported as SKIPPED",
      icon: FlaskConical,
      iconCls: "text-purple-400",
    },
    {
      key: "agent5" as const,
      title: "Agent 5: Security Reviewer",
      tag: "OPTIONAL",
      desc: "Read-only static SAST audit; skips reported as NOT_SCANNED",
      icon: ShieldCheck,
      iconCls: "text-amber-400",
    },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm">
      <div className="w-full max-w-lg bg-[#121317] border border-white/[0.1] rounded-2xl shadow-2xl overflow-hidden flex flex-col">
        <div className="px-5 py-4 border-b border-white/[0.07] flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-white/[0.05] border border-white/[0.09] flex items-center justify-center text-zinc-200">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-zinc-100 font-medium text-[14px]">Multi-Agent Topology</h3>
              <p className="text-zinc-500 text-[11px]">Configure which agents participate in this project</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="text-zinc-500 hover:text-zinc-100 p-1 rounded-lg hover:bg-white/[0.06] transition cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-2.5 max-h-[65vh] overflow-y-auto">
          {agents.map((ag) => {
            const Icon = ag.icon;
            const enabled = toggles[ag.key];
            return (
              <div
                key={ag.key}
                className="p-3 rounded-xl bg-[#16181d] border border-white/[0.07] flex items-center justify-between gap-3"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className={`h-8 w-8 rounded-lg bg-white/[0.04] border border-white/[0.08] flex items-center justify-center shrink-0 ${ag.iconCls}`}>
                    <Icon className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[12.5px] font-medium text-zinc-200 truncate">{ag.title}</span>
                      <span className="text-[9.5px] bg-white/[0.05] text-zinc-400 px-1.5 py-0.5 rounded border border-white/[0.08] shrink-0">
                        {ag.tag}
                      </span>
                    </div>
                    <p className="text-[11px] text-zinc-500 mt-0.5">{ag.desc}</p>
                  </div>
                </div>
                <button
                  type="button"
                  aria-label={`Toggle ${ag.title}`}
                  onClick={() => handleToggle(ag.key)}
                  className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 focus:outline-none ${
                    enabled ? "bg-emerald-500" : "bg-zinc-700"
                  }`}
                >
                  <span
                    className={`pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow transition duration-200 ${
                      enabled ? "translate-x-4" : "translate-x-0"
                    }`}
                  />
                </button>
              </div>
            );
          })}
        </div>

        <div className="px-5 py-3 border-t border-white/[0.07] bg-[#111216] flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-[11px] text-zinc-500">
            <AlertCircle className="h-3.5 w-3.5" />
            <span>All 5 agents can be toggled independently</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-3 py-1.5 rounded-lg border border-white/[0.1] text-zinc-300 hover:text-zinc-100 hover:bg-white/[0.05] text-[12px] transition cursor-pointer"
            >
              Cancel
            </button>
            <button
              onClick={handleSave}
              className="px-4 py-1.5 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[12px] flex items-center gap-1.5 transition cursor-pointer"
            >
              <Check className="h-3.5 w-3.5" /> Save Changes
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
