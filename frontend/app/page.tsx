"use client";



import React, { useState, useEffect, useRef } from "react";

import {
  Plus,
  Loader2,
  X,
  Download,
} from "lucide-react";

import {

  fetchProjects,
  deleteProject,

  fetchProjectArtifacts,

  fetchProjectBranches,

  fetchProjectDiff,

  fetchProjectFileContent,

  fetchProjectMessages,

  downloadProjectArchive,

  createProject,

  fetchProjectAgents,

  updateProjectAgents,

  startWorkflow,

  resolveApproval,

  subscribeToWorkflowStream,
  WorkflowStreamHandle,
  cancelWorkflow,
  runProject,
  stopProject,
  fetchProjectStatus,
  ProjectItem,
  ArtifactItem,
  fetchAnalyticsOverview,
  fetchAnalyticsQAReports,
  AnalyticsOverview,
  AnalyticsQARunItem,
} from "@/lib/api";

import { LoginGate, AuthSessionContext } from "@/components/auth/LoginGate";
import { TeamAccessModal } from "@/components/auth/TeamAccessModal";

import { AgentConfigModal } from "@/components/AgentConfigModal";
import { ProjectSidebar } from "@/components/sidebar/ProjectSidebar";
import { ActivityBar } from "@/components/layout/ActivityBar";
import { TopHeader } from "@/components/layout/TopHeader";
import { DiffViewer } from "@/components/panes/DiffViewer";
import { ArtifactViewer } from "@/components/panes/ArtifactViewer";
import { TestResultsTable } from "@/components/panes/TestResultsTable";
import { SecurityReportTable } from "@/components/panes/SecurityReportTable";
import { TelemetryPanel } from "@/components/panes/TelemetryPanel";
import { AnalyticsDashboardModal } from "@/components/AnalyticsDashboardModal";



import { ChatMessage } from "@/components/chat/types";
import { ChatPanel } from "@/components/chat/ChatPanel";

export default function WorkspacePage() {
  return (
    <LoginGate>
      {(session) => <WorkspaceContent session={session} />}
    </LoginGate>
  );
}

function WorkspaceContent({ session }: { session: AuthSessionContext }) {
  const canManageProjects =
    !session.authEnabled ||
    session.user?.role === "ADMIN" ||
    session.user?.role === "ARCHITECT";
  const [actionError, setActionError] = useState<string | null>(null);

  const [projects, setProjects] = useState<ProjectItem[]>([]);

  const [selectedProject, setSelectedProject] = useState<ProjectItem | null>(null);

  const [artifacts, setArtifacts] = useState<ArtifactItem[]>([]);

  const [codeDiff, setCodeDiff] = useState<string>("");

  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const [activeTab, setActiveTab] = useState<"artifacts" | "diff" | "tests" | "security" | "telemetry">("artifacts");
  const [showAnalyticsModal, setShowAnalyticsModal] = useState(false);
  const [showTeamModal, setShowTeamModal] = useState(false);
  const [liveQaRuns, setLiveQaRuns] = useState<AnalyticsQARunItem[]>([]);
  const [quickTelemetry, setQuickTelemetry] = useState<AnalyticsOverview | null>(null);
  const [leftWidth, setLeftWidth] = useState<number>(248);
  const [rightWidth, setRightWidth] = useState<number>(400);
  const [showLeftSidebar, setShowLeftSidebar] = useState<boolean>(true);
  const [showRightPanel, setShowRightPanel] = useState<boolean>(true);
  const [resizingPane, setResizingPane] = useState<"left" | "right" | null>(null);

  useEffect(() => {
    const id = requestAnimationFrame(() => {
      try {
        const savedLeft = Number(localStorage.getItem("aaise_left_width"));
        if (Number.isFinite(savedLeft) && savedLeft >= 180 && savedLeft <= 420) {
          setLeftWidth(savedLeft);
        }
        const savedRight = Number(localStorage.getItem("aaise_right_width"));
        if (Number.isFinite(savedRight) && savedRight >= 280 && savedRight <= 720) {
          setRightWidth(savedRight);
        }
      } catch {}
    });
    return () => cancelAnimationFrame(id);
  }, []);

  useEffect(() => {
    if (!resizingPane) return;
    const handleMouseMove = (e: MouseEvent) => {
      if (resizingPane === "left") {
        const next = Math.min(420, Math.max(180, e.clientX - 48));
        setLeftWidth(next);
      } else {
        const next = Math.min(720, Math.max(280, window.innerWidth - e.clientX));
        setRightWidth(next);
      }
    };
    const handleMouseUp = () => {
      setResizingPane(null);
      try {
        localStorage.setItem("aaise_left_width", String(leftWidth));
        localStorage.setItem("aaise_right_width", String(rightWidth));
      } catch {}
    };
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [resizingPane, leftWidth, rightWidth]);

  const [viewingFile, setViewingFile] = useState<{ path: string; content: string } | null>(null);
  const [isCancelling] = useState(false);

  const handleOpenArtifact = async (filePath: string) => {
    if (!selectedProject?.id) return;
    try {
      const c = await fetchProjectFileContent(selectedProject.id, filePath);
      setViewingFile({ path: filePath, content: c || "File is empty." });
    } catch {
      setViewingFile({ path: filePath, content: "Could not load file content." });
    }
  };

  const [inputMessage, setInputMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const isSubmittingRef = useRef(false);
  useEffect(() => {
    isSubmittingRef.current = isSubmitting;
  }, [isSubmitting]);
  const [isWorkflowRunning, setIsWorkflowRunning] = useState(false);
  const [gitPushUrl, setGitPushUrl] = useState("");
  const [isPushingGit, setIsPushingGit] = useState(false);
  const [mockGitPushUrl, setMockGitPushUrl] = useState("");
  const [isPushingMockGit, setIsPushingMockGit] = useState(false);

  const [currentRunId, setCurrentRunId] = useState<string | null>(null);

  const [activeApprovalId, setActiveApprovalId] = useState<string | null>(null);

  const [streamStatus, setStreamStatus] = useState<string>("idle");

  const [feedbackInput, setFeedbackInput] = useState("");

  const [showConfigModal, setShowConfigModal] = useState(false);
  const [showCreateProjectModal, setShowCreateProjectModal] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const [createProjectError, setCreateProjectError] = useState<string | null>(null);

  const [selectedAgent, setSelectedAgent] = useState<{ id: string; name: string; color: string }>({
    id: "auto",
    name: "Auto (All Agents)",
    color: "text-cyan-400",
  });

  const [availableBranches, setAvailableBranches] = useState<string[]>([]);

  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);

  const [activeNavView, setActiveNavView] = useState<"projects" | "agents" | "runs" | "artifacts" | "git" | "analytics">("projects");

  const chatInputRef = useRef<HTMLTextAreaElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const activeEventSourceRef = useRef<WorkflowStreamHandle | null>(null);

  // Dynamic project agents toggle states (All 5 agents independently toggleable)
  const [agentToggles, setAgentToggles] = useState({
    agent1: true,
    agent2: true,
    agent3: true,
    agent4: true,
    agent5: true,
  });

  const handleSaveModalToggles = async (newToggles: { agent1: boolean; agent2: boolean; agent3: boolean; agent4: boolean; agent5: boolean }) => {
    setActionError(null);
    if (selectedProject?.id) {
      try {
        await updateProjectAgents(selectedProject.id, newToggles);
        setAgentToggles(newToggles);
      } catch (err: unknown) {
        setActionError(err instanceof Error ? err.message : "Failed to update agent configuration.");
      }
      return;
    }
    setAgentToggles(newToggles);
  };

  // Live Project Runner State
  const [isRunning, setIsRunning] = useState(false);
  const [isStartingRun, setIsStartingRun] = useState(false);
  const [runningUrl, setRunningUrl] = useState<string | null>(null);
  const [runningPort, setRunningPort] = useState<number | null>(null);
  const [mockRunningUrl, setMockRunningUrl] = useState<string | null>(null);
  const [mockRunningPort, setMockRunningPort] = useState<number | null>(null);

  const pollStatus = async (projectId: string) => {
    try {
      const res = await fetchProjectStatus(projectId, "all");
      const ch = res.channel_app;
      const mk = res.mock_vendor_api;
      const chActive = ch?.status === "RUNNING" || ch?.status === "ALREADY_RUNNING";
      const mkActive = mk?.status === "RUNNING" || mk?.status === "ALREADY_RUNNING";

      setRunningPort(chActive ? ch?.port || null : null);
      setRunningUrl(chActive ? ch?.url || (ch?.port ? `http://localhost:${ch.port}` : null) : null);
      setMockRunningPort(mkActive ? mk?.port || null : null);
      setMockRunningUrl(mkActive ? mk?.url || (mk?.port ? `http://localhost:${mk.port}` : null) : null);
      setIsRunning(Boolean(chActive || mkActive));
    } catch (err: unknown) {
      setIsRunning(false);
      if (err instanceof Error && err.name === "PermissionError") {
        setActionError(err.message);
      }
    }
  };

  useEffect(() => {
    if (!selectedProject?.id) return;
    const projectId = selectedProject.id;
    const initial = setTimeout(() => {
      void pollStatus(projectId);
    }, 0);
    const interval = setInterval(() => {
      void pollStatus(projectId);
    }, 4000);
    return () => {
      clearTimeout(initial);
      clearInterval(interval);
    };
  }, [selectedProject?.id]);

  const msgsCount = messages.length;
  useEffect(() => {
    if (!selectedProject?.id) return;
    fetchAnalyticsOverview(selectedProject.id)
      .then((ov) => {
        if (ov) setQuickTelemetry(ov);
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.name === "PermissionError") setActionError(err.message);
      });
    fetchAnalyticsQAReports(selectedProject.id)
      .then((qa) => {
        if (qa?.test_runs) setLiveQaRuns(qa.test_runs);
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.name === "PermissionError") setActionError(err.message);
      });
  }, [selectedProject?.id, activeTab, msgsCount]);

  const handleRunProject = async () => {
    if (!selectedProject?.id || isStartingRun) return;
    setIsStartingRun(true);
    try {
      const res = await runProject(selectedProject.id, "all");
      const ch = res.channel_app;
      const mk = res.mock_vendor_api;
      const chInfo = ch?.info || ch;
      const mkInfo = mk?.info || mk;
      const chActive = ch?.status === "RUNNING" || ch?.status === "ALREADY_RUNNING";
      const mkActive = mk?.status === "RUNNING" || mk?.status === "ALREADY_RUNNING";

      if (chActive || mkActive || res.status === "RUNNING" || res.status === "ALREADY_RUNNING") {
        setIsRunning(true);
        if (chActive && chInfo) {
          const p = chInfo.port;
          setRunningPort(p || null);
          setRunningUrl(chInfo.url || (p ? `http://localhost:${p}` : null));
        } else {
          setRunningPort(null);
          setRunningUrl(null);
        }
        if (mkActive && mkInfo) {
          const mp = mkInfo.port;
          setMockRunningPort(mp || null);
          setMockRunningUrl(mkInfo.url || (mp ? `http://localhost:${mp}` : null));
        } else {
          setMockRunningPort(null);
          setMockRunningUrl(null);
        }
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      alert(`Could not start project: ${msg}`);
    } finally {
      setIsStartingRun(false);
    }
  };

  const handleStopProject = async () => {
    if (!selectedProject?.id) return;
    try {
      await stopProject(selectedProject.id);
      setIsRunning(false);
      setRunningUrl(null);
      setRunningPort(null);
      setMockRunningUrl(null);
      setMockRunningPort(null);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e);
      alert(`Could not stop project: ${msg}`);
    }
  };



  // Keep selectedAgent active only if enabled; otherwise compute safe active agent

  const isAgentDisabled =

    (selectedAgent.id === "agent2" && !agentToggles.agent2) ||

    (selectedAgent.id === "agent4" && !agentToggles.agent4) ||

    (selectedAgent.id === "agent5" && !agentToggles.agent5);



  const currentActiveAgent = isAgentDisabled

    ? { id: "auto", name: "Auto (All Agents)", color: "text-cyan-400" }

    : selectedAgent;



  // Load existing projects from DB on mount and restore last selected project
  useEffect(() => {
    fetchProjects()
      .then((data) => {
        setProjects(data);
        if (data.length > 0) {
          const savedId = typeof window !== "undefined" ? localStorage.getItem("aaise_selected_project_id") : null;
          const matched = savedId ? data.find((p) => p.id === savedId) : null;
          setSelectedProject(matched || data[0]);
        }
      })
      .catch((err: unknown) => {
        if (err instanceof Error && err.name === "PermissionError") setActionError(err.message);
      });
  }, []);

  // Persist selected project to localStorage
  useEffect(() => {
    if (selectedProject?.id && typeof window !== "undefined") {
      localStorage.setItem("aaise_selected_project_id", selectedProject.id);
    }
  }, [selectedProject?.id]);

  const handleSelectProject = (p: ProjectItem) => {
    if (selectedProject?.id === p.id) return;
    if (activeEventSourceRef.current) {
      activeEventSourceRef.current.close();
      activeEventSourceRef.current = null;
    }
    setIsWorkflowRunning(false);
    setStreamStatus("ready");
    setMessages([]);
    setArtifacts([]);
    setCodeDiff("");
    setGitPushUrl("");
    setMockGitPushUrl("");
    setCurrentRunId(null);
    setActiveApprovalId(null);
    setSelectedProject(p);
  };

  const handleDeleteProject = async (projectId: string, projectName: string) => {
    if (!window.confirm(`Are you sure you want to delete project "${projectName}"?`)) return;
    setActionError(null);
    try {
      const ok = await deleteProject(projectId);
      if (ok) {
        const remaining = projects.filter((p) => p.id !== projectId);
        setProjects(remaining);
        if (selectedProject?.id === projectId) {
          if (remaining.length > 0) {
            handleSelectProject(remaining[0]);
          } else {
            setSelectedProject(null);
            setMessages([]);
            setArtifacts([]);
            setCodeDiff("");
            setCurrentRunId(null);
            setActiveApprovalId(null);
          }
        }
      }
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "Failed to delete project.");
    }
  };

  const handleDownloadProject = async () => {
    if (!selectedProject?.id) return;
    setActionError(null);
    try {
      await downloadProjectArchive(selectedProject.id, selectedProject.name);
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : "Failed to download project archive.");
    }
  };

  const handleCreateProject = () => {
    setNewProjectName(`Project ${projects.length + 1}`);
    setCreateProjectError(null);
    setShowCreateProjectModal(true);
  };

  const handleConfirmCreateProject = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const defaultName = `Project ${projects.length + 1}`;
    const finalName = newProjectName.trim() || defaultName;
    setIsCreatingProject(true);
    setCreateProjectError(null);
    try {
      const freshDefaults = { agent1: true, agent2: true, agent3: true, agent4: true, agent5: true };
      const p = await createProject(finalName, undefined, undefined, undefined, freshDefaults);
      setAgentToggles(freshDefaults);
      setProjects((prev) => [p, ...prev]);
      handleSelectProject(p);
      setShowCreateProjectModal(false);
    } catch (err: unknown) {
      console.error("Create project failed:", err);
      const msg = err instanceof Error ? err.message : "Could not connect to backend API (port 8081).";
      setCreateProjectError(msg);
    } finally {
      setIsCreatingProject(false);
    }
  };

  const handleQuickGitPush = async (explicitUrl?: string, targetRepo: "channel" | "mock" = "channel") => {
    const isMockTarget = targetRepo === "mock";
    const sourceUrl = explicitUrl || (isMockTarget ? mockGitPushUrl : gitPushUrl) || "";
    const rawUrl = sourceUrl.trim();
    if (!rawUrl) return;

    const cleanedUrl = rawUrl.replace(/^push\s+/i, "").replace(/^(?:channel|mock|vendor|app|main)\s*[:=]\s*/i, "").trim();
    const pushCommand = isMockTarget ? `push mock: ${cleanedUrl}` : `push channel: ${cleanedUrl}`;

    if (isMockTarget) {
      setIsPushingMockGit(true);
    } else {
      setIsPushingGit(true);
    }
    setIsSubmitting(false);

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      sender: "user",
      senderName: "You",
      timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      text: pushCommand,
    };
    setMessages((prev) => [...prev, userMsg]);
    try {
      const resp = await startWorkflow({
        project_id: selectedProject?.id,
        user_requirement: pushCommand,
      });
      if (resp.assistant_reply) {
        setMessages((prev) => [
          ...prev,
          {
            id: `assistant-${Date.now()}`,
            sender: "assistant",
            senderName: "AAISE Assistant",
            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            text: resp.assistant_reply,
          },
        ]);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      alert("Git push failed: " + msg);
    } finally {
      if (isMockTarget) {
        setIsPushingMockGit(false);
      } else {
        setIsPushingGit(false);
      }
      setIsSubmitting(false);
    }
  };

  // Auto-scroll to bottom of chat
  useEffect(() => {
    if (messages.length > 0) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages.length, selectedProject?.id]);



  // Fetch real artifacts, diff & persistent chat messages whenever selected project changes
  useEffect(() => {
    if (!selectedProject?.id) return;

    let isMounted = true;

    // Reset local project state immediately to prevent stale project leakage,
    // but preserve optimistic pending message if user just submitted a new requirement
    if (activeEventSourceRef.current) {
      activeEventSourceRef.current.close();
      activeEventSourceRef.current = null;
    }
    queueMicrotask(() => {
      if (!isMounted) return;
      setMessages((prev) => (isSubmittingRef.current && prev.length > 0 ? prev : []));
      setArtifacts([]);
      setCodeDiff("");
      setGitPushUrl("");
      setMockGitPushUrl("");
      setCurrentRunId(null);
      setActiveApprovalId(null);
      setIsWorkflowRunning(false);
      setStreamStatus("ready");
    });

    const handleReadErr = (err: unknown) => {
      if (isMounted && err instanceof Error && err.name === "PermissionError") {
        setActionError(err.message);
      }
    };

    fetchProjectArtifacts(selectedProject.id).then((arts) => {
      if (isMounted) setArtifacts(arts);
    }).catch(handleReadErr);

    fetchProjectDiff(selectedProject.id).then((diff) => {
      if (isMounted) setCodeDiff(diff);
    }).catch(handleReadErr);

    fetchProjectBranches(selectedProject.id).then((bData) => {
      if (isMounted) {
        if (bData && bData.branches && bData.branches.length > 0) {
          setAvailableBranches(bData.branches);
          if (bData.current_branch) {
            setSelectedProject((prev) => prev ? { ...prev, current_branch: bData.current_branch || undefined } : prev);
          }
        } else {
          setAvailableBranches([]);
          setSelectedProject((prev) => prev ? { ...prev, current_branch: undefined } : prev);
        }
      }
    }).catch(handleReadErr);

    fetchProjectAgents(selectedProject.id).then((res) => {
      if (isMounted && res && res.toggles) {
        setAgentToggles(res.toggles);
      }
    }).catch(handleReadErr);

    fetchProjectMessages(selectedProject.id).then((data) => {
      if (isMounted) {
        if (data && data.messages && data.messages.length > 0) {
          setMessages(data.messages);
          const pendingApproval = data.messages.find((m) => m.isApprovalCard && m.approvalId);
          if (pendingApproval && pendingApproval.approvalId) {
            setActiveApprovalId(pendingApproval.approvalId);
          } else {
            setActiveApprovalId(null);
          }
        } else {
          setMessages((prev) => (isSubmittingRef.current && prev.length > 0 ? prev : []));
          setActiveApprovalId(null);
        }
        if (data && data.run_id) {
          setCurrentRunId(data.run_id);
        } else {
          setCurrentRunId(null);
        }
        if (data && data.run_status === "RUNNING") {
          setIsWorkflowRunning(true);
          setStreamStatus("running");
        } else if (data && data.run_status === "WAITING_FOR_APPROVAL") {
          setIsWorkflowRunning(false);
          setStreamStatus("waiting_approval");
        } else {
          setIsWorkflowRunning(false);
          setStreamStatus("ready");
        }
      }
    }).catch(handleReadErr);

    return () => {
      isMounted = false;
    };
  }, [selectedProject?.id]);

  // Auto-sync real-time status, messages & artifacts from backend
  useEffect(() => {
    if (!selectedProject?.id) return;
    let isCancelled = false;
    const activeProjectId = selectedProject.id;
    const handlePollErr = (err: unknown) => {
      if (!isCancelled && err instanceof Error && err.name === "PermissionError") {
        setActionError(err.message);
      }
    };

    const interval = setInterval(() => {
      fetchAnalyticsOverview(activeProjectId).then((ov) => {
        if (!isCancelled && ov) setQuickTelemetry(ov);
      }).catch(handlePollErr);
      fetchProjectMessages(activeProjectId).then((data) => {
        if (isCancelled) return;
        if (data) {
          if (data.run_id) {
            setCurrentRunId(data.run_id);
          } else {
            setCurrentRunId(null);
          }
          if (data.run_status === "RUNNING") {
            setIsWorkflowRunning(true);
            setStreamStatus((prev) => (prev === "idle" || prev === "ready" ? "running" : prev));
          } else if (data.run_status === "WAITING_FOR_APPROVAL") {
            setIsWorkflowRunning(false);
            setStreamStatus("waiting_approval");
          } else {
            setIsWorkflowRunning(false);
            setStreamStatus((prev) => (prev === "running" || prev === "streaming" ? "ready" : prev));
          }

          if (data.messages && data.messages.length > 0) {
            setMessages((prev) => {
              if (prev.length > data.messages.length) {
                const last = prev[prev.length - 1];
                if (last.sender === "user" || isSubmitting) {
                  return prev;
                }
              }
              if (JSON.stringify(data.messages) !== JSON.stringify(prev)) {
                return data.messages;
              }
              return prev;
            });
            const pendingApproval = data.messages.find((m) => m.isApprovalCard && m.approvalId);
            if (pendingApproval && pendingApproval.approvalId) {
              setActiveApprovalId(pendingApproval.approvalId);
            }
          } else if (!isSubmitting) {
            setMessages([]);
            setActiveApprovalId(null);
          }
        }
      }).catch(handlePollErr);
      fetchProjectArtifacts(activeProjectId).then((arts) => {
        if (!isCancelled) setArtifacts(arts);
      }).catch(handlePollErr);
      fetchProjectDiff(activeProjectId).then((d) => {
        if (!isCancelled) setCodeDiff(d);
      }).catch(handlePollErr);
    }, 2500);

    return () => {
      isCancelled = true;
      clearInterval(interval);
    };

  }, [selectedProject?.id, isSubmitting]);



  // SSE Stream Listener

  useEffect(() => {
    if (!currentRunId) return;
    let isClosed = false;

    if (activeEventSourceRef.current) {
      activeEventSourceRef.current.close();
      activeEventSourceRef.current = null;
    }

    const es = subscribeToWorkflowStream(
      currentRunId,

      (eventData) => {
        if (isClosed) return;

        if (eventData.event === "approval_requested") {

          setActiveApprovalId(eventData.approval_id as string);

          setMessages((prev) => {
            const hasApproval = prev.some(
              (m) => m.approvalRequired || m.isApprovalCard || (eventData.approval_id && m.approvalId === eventData.approval_id)
            );
            if (hasApproval) {
              return prev.map((m) =>
                m.approvalRequired || m.isApprovalCard
                  ? { ...m, approvalId: (eventData.approval_id as string) || m.approvalId, status: "PENDING", isApproved: false }
                  : m
              );
            }
            return [
              ...prev,
              {
                id: `approval-${eventData.approval_id || Date.now()}`,
                sender: "agent1",
                senderName: "Agent 1: Documentation Reviewer",
                timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
                approvalRequired: true,
                isApprovalCard: true,
                approvalId: eventData.approval_id as string,
                status: "PENDING",
                isApproved: false,
              },
            ];
          });

          // Refresh real artifacts

          if (selectedProject?.id) {

            fetchProjectArtifacts(selectedProject.id).then((arts) => setArtifacts(arts));

          }

        } else if (eventData.event === "stream_end") {
          const evStatus = String(eventData.status || "").toUpperCase();
          const isTerminal =
            eventData.terminal === true ||
            evStatus === "COMPLETED" ||
            evStatus === "FAILED" ||
            evStatus === "CANCELLED" ||
            evStatus === "AWAITING_APPROVAL" ||
            evStatus === "RELEASE_BLOCKED";

          if (isTerminal) {
            setStreamStatus("ready");
            setIsWorkflowRunning(false);
            setIsSubmitting(false);
            es.close();
          }

          if (selectedProject?.id) {
            fetchProjectArtifacts(selectedProject.id).then((arts) => setArtifacts(arts));
          }

        } else if (eventData.event === "stream_timeout") {
          setStreamStatus("streaming");
          es.close();
        } else {
          setStreamStatus("streaming");
        }

      },

      (err) => {

        console.warn("SSE stream info:", err);

      }

    );

    activeEventSourceRef.current = es;

    return () => {
      isClosed = true;
      es.close();
      activeEventSourceRef.current = null;
    };
  }, [currentRunId, selectedProject?.id]);



  // Handle User Message / Workflow Trigger

  const handleSendMessage = async (e?: React.FormEvent, overrideText?: string) => {

    if (e) e.preventDefault();

    const effectiveText = overrideText !== undefined ? overrideText.trim() : inputMessage.trim();

    if ((!effectiveText && attachedFiles.length === 0) || isSubmitting) return;



    const userText = effectiveText;

    const filesToSend = overrideText !== undefined ? [] : [...attachedFiles];

    if (overrideText === undefined) {
      setInputMessage("");
      if (chatInputRef.current) {
        chatInputRef.current.style.height = "auto";
      }
      setAttachedFiles([]);
    }

    setIsSubmitting(true);



    const userMsg: ChatMessage = {

      id: `user-${Date.now()}`,

      sender: "user",

      senderName: "You",

      timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),

      text: userText || (filesToSend.length > 0 ? `Please implement the attached software requirements document.` : ""),

      attachedFiles: filesToSend.map((f) => ({
        name: f.name,
        size: f.size,
        type: f.type,
      })),

    };

    setMessages((prev) => [...prev, userMsg]);



    try {

      const resp = await startWorkflow(

        {

          project_id: selectedProject?.id,

          project_name: selectedProject ? undefined : (filesToSend[0]?.name.replace(/\.[^/.]+$/, "") || userText.slice(0, 24)),

          user_requirement: userText || "Please implement the attached software requirements document.",

          target_agent: selectedAgent.id,

        },

        filesToSend

      );



      // If response is a greeting / conversational reply / Q&A answer:
      if (resp.is_greeting && resp.assistant_reply) {
        setIsSubmitting(false);
        const activeProjId = selectedProject?.id || (resp.project_id ? String(resp.project_id) : null);
        if (activeProjId) {
          try {
            const data = await fetchProjectMessages(activeProjId);
            if (data && data.messages && data.messages.length > 0) {
              setMessages(data.messages);
              return;
            }
          } catch {
            // fallback to local append
          }
        }
        setMessages((prev) => [
          ...prev,
          {
            id: `assistant-${Date.now()}`,
            sender: "assistant",
            senderName: "AAISE Assistant",
            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            text: resp.assistant_reply,
          },
        ]);
        return;
      }



      // If genuine requirement was submitted:

      if (resp.workflow_run_id) {
        setCurrentRunId(resp.workflow_run_id);
        setIsWorkflowRunning(true);
        setStreamStatus("running");
      }



      // Refresh project list if a new one was auto-created

      const updatedProjects = await fetchProjects();

      setProjects(updatedProjects);

      if (!selectedProject && updatedProjects.length > 0) {

        setSelectedProject(updatedProjects[0]);

      }



      if (currentActiveAgent.id === "agent4" || userText.toLowerCase().includes("agent4") || userText.toLowerCase().includes("qa")) {

        setMessages((prev) => [

          ...prev,

          {

            id: `agent4-${Date.now()}`,

            sender: "agent4",

            senderName: "Agent 4: Independent QA",

            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),

            text: "Running Agent 4 (Independent Black-Box QA) and Agent 5 (Security SAST Audit) against the application...",

          },

        ]);

      } else if (currentActiveAgent.id === "agent5" || userText.toLowerCase().includes("agent5") || userText.toLowerCase().includes("security")) {

        setMessages((prev) => [

          ...prev,

          {

            id: `agent5-${Date.now()}`,

            sender: "agent5",

            senderName: "Agent 5: Security Reviewer",

            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),

            text: "Running Agent 5 (Security SAST Audit) against the application...",

          },

        ]);

      } else {

        setMessages((prev) => [

          ...prev,

          {

            id: `agent1-${Date.now()}`,

            sender: "agent1",

            senderName: "Agent 1 (Requirements & Design)",

            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),

            text: "Analyzing software requirements and architecture boundaries. Generating Technical Design Document (TDD) and Test Specifications...",

          },

        ]);

      }

    } catch (err) {

      console.error("Workflow error:", err);

    } finally {

      setIsSubmitting(false);

    }

  };

  // Handle Workflow Cancellation (Stop Button) — only report cancelled after backend confirmation
  const handleCancelWorkflow = async () => {
    const runIdToCancel = currentRunId;
    const projIdToCancel = selectedProject?.id;
    if (!runIdToCancel && !projIdToCancel) {
      setIsSubmitting(false);
      setIsWorkflowRunning(false);
      setStreamStatus("ready");
      return;
    }

    try {
      await (runIdToCancel
        ? cancelWorkflow({ runId: runIdToCancel })
        : cancelWorkflow({ projectId: projIdToCancel }));

      setIsSubmitting(false);
      setIsWorkflowRunning(false);
      setStreamStatus("ready");
      if (activeEventSourceRef.current) {
        activeEventSourceRef.current.close();
        activeEventSourceRef.current = null;
      }

      if (projIdToCancel) {
        try {
          const data = await fetchProjectMessages(projIdToCancel);
          if (data && data.messages) setMessages(data.messages);
        } catch {}
      }
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : "Failed to cancel workflow.";
      setMessages((prev) => [
        ...prev,
        {
          id: `sys-cancel-err-${Date.now()}`,
          sender: "assistant",
          senderName: "AAISE Orchestrator",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: `Cancellation failed: ${errMsg}`,
        },
      ]);
    }
  };

  // Handle Human Approval Gate (Approve) — only mark APPROVED after backend confirmation
  const handleApprove = async (overrideApprovalId?: string) => {
    const targetApprovalId = overrideApprovalId || activeApprovalId;
    if (!targetApprovalId) {
      setMessages((prev) => [
        ...prev,
        {
          id: `sys-approve-err-${Date.now()}`,
          sender: "assistant",
          senderName: "AAISE Orchestrator",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: "Cannot approve: no pending approval ID found.",
        },
      ]);
      return;
    }

    setIsSubmitting(true);
    try {
      await resolveApproval({
        approval_id: targetApprovalId,
        approved: true,
      });

      setIsWorkflowRunning(true);
      setStreamStatus("running");
      setMessages((prev) => [
        ...prev.map((msg) =>
          (msg.approvalRequired || msg.isApprovalCard) && msg.approvalId === targetApprovalId
            ? { ...msg, status: "APPROVED", isApproved: true }
            : msg
        ),
        {
          id: `sys-approve-${Date.now()}`,
          sender: "assistant",
          senderName: "AAISE Orchestrator",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: "Approval granted. Resuming workflow execution...",
        },
      ]);
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : "Approval request failed.";
      setIsWorkflowRunning(false);
      setStreamStatus("ready");
      setMessages((prev) => [
        ...prev,
        {
          id: `sys-approve-fail-${Date.now()}`,
          sender: "assistant",
          senderName: "AAISE Orchestrator",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: `Approval failed (still PENDING): ${errMsg}`,
        },
      ]);
    } finally {
      setIsSubmitting(false);
    }
  };

  // Handle Human Approval Gate (Request Changes) — only mark REJECTED after backend confirmation
  const handleRequestChanges = async (overrideApprovalId?: string, explicitFeedback?: string) => {
    const feedback = (explicitFeedback || feedbackInput || "").trim() || "Please revise specifications according to requested changes.";
    const targetApprovalId = overrideApprovalId || activeApprovalId;
    if (!targetApprovalId) {
      return;
    }

    setIsSubmitting(true);
    try {
      await resolveApproval({
        approval_id: targetApprovalId,
        approved: false,
        comments: feedback,
      });

      setIsWorkflowRunning(true);
      setStreamStatus("running");
      setFeedbackInput("");
      setMessages((prev) => [
        ...prev.map((m) =>
          (m.approvalRequired || m.isApprovalCard) && m.approvalId === targetApprovalId
            ? { ...m, status: "REJECTED", isApproved: false }
            : m
        ),
        {
          id: `user-rev-${Date.now()}`,
          sender: "user",
          senderName: "You",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: `Requested Changes to Specifications:\n${feedback}`,
        },
        {
          id: `agent1-rev-${Date.now() + 1}`,
          sender: "agent1",
          senderName: "Agent 1: Documentation Reviewer",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: "Analyzing requested changes. Revising Technical Design Document (TDD) and Test Specifications...",
        },
      ]);
    } catch (err: unknown) {
      const errMsg = err instanceof Error ? err.message : "Revision request failed.";
      setIsWorkflowRunning(false);
      setStreamStatus("ready");
      setMessages((prev) => [
        ...prev,
        {
          id: `sys-rev-fail-${Date.now()}`,
          sender: "assistant",
          senderName: "AAISE Orchestrator",
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          text: `Could not submit requested changes (approval still PENDING): ${errMsg}`,
        },
      ]);
    } finally {
      setIsSubmitting(false);
    }
  };



  return (

    <div
      className={`flex h-screen w-screen bg-[#0d0e11] text-zinc-200 overflow-hidden text-[13px] ${
        resizingPane ? "select-none cursor-col-resize" : ""
      }`}
    >

      <ActivityBar
        activeNavView={activeNavView}
        setActiveNavView={setActiveNavView}
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        currentRunId={currentRunId}
        streamStatus={streamStatus}
        showAnalyticsModal={showAnalyticsModal}
        onOpenAnalytics={() => setShowAnalyticsModal(true)}
        onOpenConfig={() => setShowConfigModal(true)}
      />

      <div className="flex-1 flex flex-col min-w-0 h-full">
        <TopHeader
          projects={projects}
          selectedProject={selectedProject}
          onSelectProject={handleSelectProject}
          onCreateProject={handleCreateProject}
          onOpenConfigModal={() => setShowConfigModal(true)}
          onOpenAnalyticsModal={() => setShowAnalyticsModal(true)}
          quickTelemetry={quickTelemetry}
          isRunning={isRunning}
          runningPort={runningPort}
          runningUrl={runningUrl}
          mockRunningPort={mockRunningPort}
          mockRunningUrl={mockRunningUrl}
          isStartingRun={isStartingRun}
          onRunProject={handleRunProject}
          onStopProject={handleStopProject}
          showLeftSidebar={showLeftSidebar}
          onToggleLeftSidebar={() => setShowLeftSidebar((v) => !v)}
          showRightPanel={showRightPanel}
          onToggleRightPanel={() => setShowRightPanel((v) => !v)}
          authEnabled={session.authEnabled}
          currentUser={session.user}
          onSignOut={session.signOut}
          onOpenTeamModal={() => setShowTeamModal(true)}
          canCreateProject={canManageProjects}
          canConfigureAgents={canManageProjects}
        />

        {actionError && (
          <div
            role="alert"
            className="px-3 py-1.5 bg-rose-500/15 border-b border-rose-500/30 text-rose-200 text-[12px] flex items-center justify-between shrink-0"
          >
            <span>{actionError}</span>
            <button
              type="button"
              onClick={() => setActionError(null)}
              className="text-rose-300 hover:text-white p-0.5 rounded cursor-pointer"
              title="Dismiss"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="flex-1 flex min-h-0 overflow-hidden">

          {showLeftSidebar && (
            <>
              <div style={{ width: leftWidth }} className="shrink-0 h-full overflow-hidden">
                <ProjectSidebar
                  projects={projects}
                  selectedProject={selectedProject}
                  agentToggles={agentToggles}
                  onSelectProject={handleSelectProject}
                  onDeleteProject={handleDeleteProject}
                  onCreateProject={handleCreateProject}
                  onOpenConfigModal={() => setShowConfigModal(true)}
                  canCreateProject={canManageProjects}
                  canDeleteProject={canManageProjects}
                  canConfigureAgents={canManageProjects}
                />
              </div>
              <div
                onMouseDown={(e) => {
                  e.preventDefault();
                  setResizingPane("left");
                }}
                onDoubleClick={() => {
                  setLeftWidth(248);
                  try { localStorage.setItem("aaise_left_width", "248"); } catch {}
                }}
                title="Drag to resize sidebar (double-click to reset)"
                className="w-[5px] -mx-[2px] z-20 shrink-0 cursor-col-resize group flex items-center justify-center"
              >
                <div
                  className={`w-[1px] h-full transition-colors ${
                    resizingPane === "left"
                      ? "bg-zinc-400"
                      : "bg-white/[0.07] group-hover:bg-zinc-500/80"
                  }`}
                />
              </div>
            </>
          )}

          <ChatPanel
            messages={messages}
            streamStatus={streamStatus}
            isSubmitting={isSubmitting}
            isWorkflowRunning={isWorkflowRunning}
            isCancelling={isCancelling}
            inputMessage={inputMessage}
            setInputMessage={setInputMessage}
            attachedFiles={attachedFiles}
            setAttachedFiles={setAttachedFiles}
            agentToggles={agentToggles}
            currentActiveAgent={currentActiveAgent}
            setSelectedAgent={setSelectedAgent}
            gitPushUrl={gitPushUrl}
            setGitPushUrl={setGitPushUrl}
            isPushingGit={isPushingGit}
            mockGitPushUrl={mockGitPushUrl}
            setMockGitPushUrl={setMockGitPushUrl}
            isPushingMockGit={isPushingMockGit}
            hasMockRepo={artifacts.some((a) => a.file_type === "MOCK_CODE" || (a.file_path || "").startsWith("mock-vendor-api/"))}
            hasTddOrArtifacts={artifacts.length > 0}
            onSendMessage={handleSendMessage}
            onCancelWorkflow={handleCancelWorkflow}
            onClearMessages={() => setMessages([])}
            onApprove={handleApprove}
            onRequestChanges={handleRequestChanges}
            onQuickGitPush={handleQuickGitPush}
            onSubmitClarification={(answer) => handleSendMessage(undefined, answer)}
          />

          {showRightPanel && (
            <>
              <div
                onMouseDown={(e) => {
                  e.preventDefault();
                  setResizingPane("right");
                }}
                onDoubleClick={() => {
                  setRightWidth(400);
                  try { localStorage.setItem("aaise_right_width", "400"); } catch {}
                }}
                title="Drag to resize inspector (double-click to reset)"
                className="w-[5px] -mx-[2px] z-20 shrink-0 cursor-col-resize group flex items-center justify-center"
              >
                <div
                  className={`w-[1px] h-full transition-colors ${
                    resizingPane === "right"
                      ? "bg-zinc-400"
                      : "bg-white/[0.07] group-hover:bg-zinc-500/80"
                  }`}
                />
              </div>

              <div
                style={{ width: rightWidth }}
                className="shrink-0 flex flex-col bg-[#121317] overflow-hidden"
              >
                <div className="h-10 shrink-0 border-b border-white/[0.07] flex items-center justify-between px-2.5 text-[12px]">
                  <div className="flex items-center gap-0.5 h-full overflow-x-auto no-scrollbar">
                    <button
                      onClick={() => setActiveTab("artifacts")}
                      className={`h-full px-2.5 flex items-center border-b-2 transition-colors whitespace-nowrap ${
                        activeTab === "artifacts"
                          ? "border-zinc-100 text-zinc-100 font-medium"
                          : "border-transparent text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      Artifacts ({artifacts.length})
                    </button>

                    <button
                      onClick={() => {
                        setActiveTab("diff");
                        if (selectedProject?.id) {
                          fetchProjectDiff(selectedProject.id).then((d) => setCodeDiff(d));
                        }
                      }}
                      className={`h-full px-2.5 flex items-center border-b-2 transition-colors whitespace-nowrap ${
                        activeTab === "diff"
                          ? "border-zinc-100 text-zinc-100 font-medium"
                          : "border-transparent text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      Code Diff
                    </button>

                    <button
                      onClick={() => setActiveTab("tests")}
                      className={`h-full px-2.5 flex items-center border-b-2 transition-colors whitespace-nowrap ${
                        activeTab === "tests"
                          ? "border-zinc-100 text-zinc-100 font-medium"
                          : "border-transparent text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      Tests
                    </button>

                    <button
                      onClick={() => setActiveTab("security")}
                      className={`h-full px-2.5 flex items-center border-b-2 transition-colors whitespace-nowrap ${
                        activeTab === "security"
                          ? "border-zinc-100 text-zinc-100 font-medium"
                          : "border-transparent text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      Security
                    </button>

                    <button
                      onClick={() => setActiveTab("telemetry")}
                      className={`h-full px-2.5 flex items-center border-b-2 transition-colors whitespace-nowrap ${
                        activeTab === "telemetry"
                          ? "border-zinc-100 text-zinc-100 font-medium"
                          : "border-transparent text-zinc-500 hover:text-zinc-200"
                      }`}
                    >
                      Telemetry
                    </button>
                  </div>

                  {selectedProject && (
                    <button
                      type="button"
                      onClick={() => void handleDownloadProject()}
                      title="Download Project ZIP"
                      className="p-1.5 rounded-md text-zinc-500 hover:text-zinc-100 hover:bg-white/[0.06] transition shrink-0 ml-1 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                <div className="flex-1 overflow-y-auto p-3 space-y-3">
                  {activeTab === "diff" ? (
                    <DiffViewer codeDiff={codeDiff} availableBranches={availableBranches} />
                  ) : activeTab === "artifacts" ? (
                    <ArtifactViewer
                      viewingFile={viewingFile}
                      setViewingFile={setViewingFile}
                      artifacts={artifacts}
                      handleOpenArtifact={handleOpenArtifact}
                    />
                  ) : activeTab === "tests" ? (
                    <TestResultsTable
                      messages={messages}
                      liveQaRuns={liveQaRuns}
                      setShowAnalyticsModal={setShowAnalyticsModal}
                    />
                  ) : activeTab === "security" ? (
                    <SecurityReportTable messages={messages} />
                  ) : activeTab === "telemetry" ? (
                    <TelemetryPanel
                      quickTelemetry={quickTelemetry}
                      setShowAnalyticsModal={setShowAnalyticsModal}
                    />
                  ) : null}
                </div>
              </div>
            </>
          )}

        </div>

      </div>



      <AgentConfigModal

        isOpen={showConfigModal}

        onClose={() => setShowConfigModal(false)}

        agentToggles={agentToggles}

        onSave={(newToggles) => handleSaveModalToggles(newToggles)}

      />

      <AnalyticsDashboardModal
        isOpen={showAnalyticsModal}
        onClose={() => setShowAnalyticsModal(false)}
        projects={projects}
        selectedProjectId={selectedProject?.id || null}
      />

      <TeamAccessModal
        isOpen={showTeamModal}
        onClose={() => setShowTeamModal(false)}
        currentUser={session.user}
        selectedProject={selectedProject}
      />

      {showCreateProjectModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
          onClick={() => !isCreatingProject && setShowCreateProjectModal(false)}
        >
          <form
            onSubmit={handleConfirmCreateProject}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md bg-[#121317] border border-white/[0.1] rounded-2xl shadow-2xl overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-white/[0.07] flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="h-7 w-7 rounded-lg bg-white/[0.06] border border-white/[0.09] flex items-center justify-center text-zinc-200">
                  <Plus className="h-4 w-4" />
                </div>
                <div>
                  <h3 className="text-zinc-100 font-medium text-[14px]">New Project</h3>
                  <p className="text-zinc-500 text-[11px]">Create an isolated workspace for your app</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowCreateProjectModal(false)}
                disabled={isCreatingProject}
                className="text-zinc-500 hover:text-zinc-100 p-1 rounded-lg hover:bg-white/[0.06] transition cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-5 space-y-3">
              <div>
                <label className="block text-[11px] font-medium text-zinc-400 mb-1.5">
                  Project Name
                </label>
                <input
                  type="text"
                  autoFocus
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  onFocus={(e) => e.currentTarget.select()}
                  placeholder={`Project ${projects.length + 1}`}
                  disabled={isCreatingProject}
                  className="w-full bg-[#0d0e11] border border-white/[0.1] focus:border-zinc-400 focus:outline-none rounded-lg px-3 py-2 text-[13px] text-zinc-100 placeholder:text-zinc-600 transition"
                />
              </div>

              {createProjectError && (
                <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 text-[11.5px]">
                  {createProjectError}
                </div>
              )}
            </div>

            <div className="px-5 py-3 border-t border-white/[0.07] bg-[#111216] flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreateProjectModal(false)}
                disabled={isCreatingProject}
                className="px-3 py-1.5 rounded-lg border border-white/[0.1] text-zinc-300 hover:text-zinc-100 hover:bg-white/[0.05] text-[12px] transition cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isCreatingProject}
                className="px-4 py-1.5 rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-[12px] flex items-center gap-1.5 transition disabled:opacity-50 cursor-pointer"
              >
                {isCreatingProject ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Creating...</span>
                  </>
                ) : (
                  <span>Create Project</span>
                )}
              </button>
            </div>
          </form>
        </div>
      )}

    </div>

  );

}

