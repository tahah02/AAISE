"use client";



import React, { useState, useEffect, useRef } from "react";

import {
  Boxes,
  FolderGit2,
  Users,
  Play,
  FileCode2,
  GitBranch,
  Settings as SettingsIcon,
  Search,
  Bell,
  Plus,
  Code2,
  Send,
  Check,
  ChevronDown,
  Loader2,
  X,
  Download,
  Square,
  ExternalLink,
  Activity,
} from "lucide-react";

import {

  fetchProjects,
  deleteProject,

  fetchProjectArtifacts,

  fetchProjectBranches,

  fetchProjectDiff,

  fetchProjectFileContent,

  fetchProjectMessages,

  getProjectDownloadUrl,

  createProject,

  fetchProjectAgents,

  updateProjectAgents,

  startWorkflow,

  resolveApproval,

  subscribeToWorkflowStream,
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

  const [projects, setProjects] = useState<ProjectItem[]>([]);

  const [selectedProject, setSelectedProject] = useState<ProjectItem | null>(null);

  const [artifacts, setArtifacts] = useState<ArtifactItem[]>([]);

  const [codeDiff, setCodeDiff] = useState<string>("");

  const [messages, setMessages] = useState<ChatMessage[]>([]);

  const [activeTab, setActiveTab] = useState<"artifacts" | "diff" | "tests" | "security" | "telemetry">("artifacts");
  const [showAnalyticsModal, setShowAnalyticsModal] = useState(false);
  const [liveQaRuns, setLiveQaRuns] = useState<AnalyticsQARunItem[]>([]);
  const [quickTelemetry, setQuickTelemetry] = useState<AnalyticsOverview | null>(null);

  const [viewingFile, setViewingFile] = useState<{ path: string; content: string } | null>(null);

  const [isLoadingFile, setIsLoadingFile] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);



  const handleOpenArtifact = async (filePath: string) => {

    if (!selectedProject?.id) return;

    setIsLoadingFile(true);

    try {

      const c = await fetchProjectFileContent(selectedProject.id, filePath);

      setViewingFile({ path: filePath, content: c || "File is empty." });

    } catch {

      setViewingFile({ path: filePath, content: "Could not load file content." });

    } finally {

      setIsLoadingFile(false);

    }

  };

  const [inputMessage, setInputMessage] = useState("");

  const [specApproved, setSpecApproved] = useState<boolean | null>(null);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isWorkflowRunning, setIsWorkflowRunning] = useState(false);
  const [gitPushUrl, setGitPushUrl] = useState("");
  const [isPushingGit, setIsPushingGit] = useState(false);
  const [mockGitPushUrl, setMockGitPushUrl] = useState("");
  const [isPushingMockGit, setIsPushingMockGit] = useState(false);
  const [expandedDocMessages, setExpandedDocMessages] = useState<Record<string, boolean>>({});

  const toggleDocExpanded = (msgId: string) => {
    setExpandedDocMessages((prev) => ({
      ...prev,
      [msgId]: !prev[msgId],
    }));
  };

  const [currentRunId, setCurrentRunId] = useState<string | null>(null);

  const [activeApprovalId, setActiveApprovalId] = useState<string | null>(null);

  const [streamStatus, setStreamStatus] = useState<string>("idle");

  const [feedbackInput, setFeedbackInput] = useState("");

  const [showFeedbackModal, setShowFeedbackModal] = useState(false);
  const [activeFeedbackApprovalId, setActiveFeedbackApprovalId] = useState<string | null>(null);

  const [showConfigModal, setShowConfigModal] = useState(false);

  const [selectedAgent, setSelectedAgent] = useState<{ id: string; name: string; color: string }>({

    id: "auto",

    name: "Auto (All Agents)",

    color: "text-cyan-400",

  });

  const [showAgentMenu, setShowAgentMenu] = useState(false);

  const [showProjectMenu, setShowProjectMenu] = useState(false);

  const [showBranchMenu, setShowBranchMenu] = useState(false);

  const [availableBranches, setAvailableBranches] = useState<string[]>([]);

  const [attachedFiles, setAttachedFiles] = useState<File[]>([]);

  const [activeNavView, setActiveNavView] = useState<"projects" | "agents" | "runs" | "artifacts" | "git" | "analytics">("projects");

  const fileInputRef = useRef<HTMLInputElement>(null);

  const chatInputRef = useRef<HTMLTextAreaElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const activeEventSourceRef = useRef<EventSource | null>(null);



  // Dynamic project agents toggle states (All 5 agents independently toggleable)
  const [agentToggles, setAgentToggles] = useState({
    agent1: true,
    agent2: true,
    agent3: true,
    agent4: true,
    agent5: true,
  });

  const handleToggleAgent = async (agentKey: "agent1" | "agent2" | "agent3" | "agent4" | "agent5") => {
    const updated = { ...agentToggles, [agentKey]: !agentToggles[agentKey] };
    setAgentToggles(updated);
    if (selectedProject?.id) {
      await updateProjectAgents(selectedProject.id, updated);
    }
  };

  const handleSaveModalToggles = async (newToggles: { agent1: boolean; agent2: boolean; agent3: boolean; agent4: boolean; agent5: boolean }) => {
    setAgentToggles(newToggles);
    if (selectedProject?.id) {
      await updateProjectAgents(selectedProject.id, newToggles);
    }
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
    } catch {
      setIsRunning(false);
    }
  };

  useEffect(() => {
    if (!selectedProject?.id) return;
    pollStatus(selectedProject.id);
    const interval = setInterval(() => {
      pollStatus(selectedProject.id);
    }, 4000);
    return () => clearInterval(interval);
  }, [selectedProject?.id]);

  const msgsCount = messages.length;
  useEffect(() => {
    if (!selectedProject?.id) return;
    fetchAnalyticsOverview(selectedProject.id).then((ov) => {
      if (ov) setQuickTelemetry(ov);
    });
    fetchAnalyticsQAReports(selectedProject.id).then((qa) => {
      if (qa?.test_runs) setLiveQaRuns(qa.test_runs);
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
    } catch (e: any) {
      alert(`Could not start project: ${e.message || e}`);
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
    } catch (e: any) {
      alert(`Could not stop project: ${e.message || e}`);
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
    fetchProjects().then((data) => {
      setProjects(data);
      if (data.length > 0) {
        const savedId = typeof window !== "undefined" ? localStorage.getItem("aaise_selected_project_id") : null;
        const matched = savedId ? data.find((p) => p.id === savedId) : null;
        setSelectedProject(matched || data[0]);
      }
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
  };

  const handleCreateProject = async () => {
    const defaultName = `Project ${projects.length + 1}`;
    let name: string | null = null;
    try {
      name = prompt("Enter project name:", defaultName);
    } catch {
      name = defaultName;
    }
    if (name !== null) {
      const finalName = name.trim() || defaultName;
      try {
        const freshDefaults = { agent1: true, agent2: true, agent3: true, agent4: true, agent5: true };
        const p = await createProject(finalName, undefined, undefined, undefined, freshDefaults);
        setAgentToggles(freshDefaults);
        setProjects((prev) => [p, ...prev]);
        handleSelectProject(p);
        setShowProjectMenu(false);
      } catch (err: any) {
        console.error("Create project failed:", err);
        alert("Could not connect to backend API: " + (err?.message || "Server unreachable."));
      }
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
    } catch (err: any) {
      alert("Git push failed: " + (err?.message || err));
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
    setMessages((prev) => (isSubmitting && prev.length > 0 ? prev : []));
    setArtifacts([]);
    setCodeDiff("");
    setGitPushUrl("");
    setMockGitPushUrl("");
    setCurrentRunId(null);
    setActiveApprovalId(null);
    setIsWorkflowRunning(false);
    setStreamStatus("ready");

    fetchProjectArtifacts(selectedProject.id).then((arts) => {
      if (isMounted) setArtifacts(arts);
    });

    fetchProjectDiff(selectedProject.id).then((diff) => {
      if (isMounted) setCodeDiff(diff);
    });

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
    });

    fetchProjectAgents(selectedProject.id).then((res) => {
      if (isMounted && res && res.toggles) {
        setAgentToggles(res.toggles);
      }
    });

    fetchProjectMessages(selectedProject.id).then((data) => {
      if (isMounted) {
        if (data && data.messages && data.messages.length > 0) {
          setMessages(data.messages);
          const pendingApproval = data.messages.find((m: any) => m.isApprovalCard && m.approvalId);
          if (pendingApproval) {
            setActiveApprovalId(pendingApproval.approvalId);
          } else {
            setActiveApprovalId(null);
          }
        } else {
          setMessages((prev) => (isSubmitting && prev.length > 0 ? prev : []));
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
    });

    return () => {
      isMounted = false;
    };
  }, [selectedProject?.id]);

  // Auto-sync real-time status, messages & artifacts from backend
  useEffect(() => {
    if (!selectedProject?.id) return;
    let isCancelled = false;
    const activeProjectId = selectedProject.id;

    const interval = setInterval(() => {
      fetchAnalyticsOverview(activeProjectId).then((ov) => {
        if (!isCancelled && ov) setQuickTelemetry(ov);
      });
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
            const pendingApproval = data.messages.find((m: any) => m.isApprovalCard && m.approvalId);
            if (pendingApproval) {
              setActiveApprovalId(pendingApproval.approvalId);
            }
          } else if (!isSubmitting) {
            setMessages([]);
            setActiveApprovalId(null);
          }
        }
      });
      fetchProjectArtifacts(activeProjectId).then((arts) => {
        if (!isCancelled) setArtifacts(arts);
      });
      fetchProjectDiff(activeProjectId).then((d) => {
        if (!isCancelled) setCodeDiff(d);
      });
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

          setStreamStatus("ready");
          setIsWorkflowRunning(false);
          setIsSubmitting(false);

          es.close();

          if (selectedProject?.id) {

            fetchProjectArtifacts(selectedProject.id).then((arts) => setArtifacts(arts));

          }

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

  // Handle Workflow Cancellation (Stop Button)
  const handleCancelWorkflow = async () => {
    // 1. Optimistic instant UI reset (0ms delay)
    setIsSubmitting(false);
    setIsWorkflowRunning(false);
    setStreamStatus("ready");
    if (activeEventSourceRef.current) {
      activeEventSourceRef.current.close();
      activeEventSourceRef.current = null;
    }

    const runIdToCancel = currentRunId;
    const projIdToCancel = selectedProject?.id;

    // 2. Dispatch background cancel without blocking UI
    try {
      if (runIdToCancel) {
        cancelWorkflow({ runId: runIdToCancel }).catch(() => {});
      } else if (projIdToCancel) {
        cancelWorkflow({ projectId: projIdToCancel }).catch(() => {});
      }
      if (projIdToCancel) {
        setTimeout(async () => {
          try {
            const data = await fetchProjectMessages(projIdToCancel);
            if (data && data.messages) setMessages(data.messages);
          } catch {}
        }, 800);
      }
    } catch {}
  };

  // Handle Human Approval Gate (Approve)

  const handleApprove = async (overrideApprovalId?: string) => {

    setSpecApproved(true);
    setIsSubmitting(true);
    setIsWorkflowRunning(true);
    setStreamStatus("running");

    const targetApprovalId = overrideApprovalId || activeApprovalId;

    if (targetApprovalId) {

      try {

        await resolveApproval({

          approval_id: targetApprovalId,

          approved: true,

        });

      } catch (err: any) {
        console.warn("Approve failed:", err?.message || err);
      } finally {
        setIsSubmitting(false);
      }

    } else {
      setIsSubmitting(false);
    }



    setMessages((prev) => [
      ...prev.map((msg) =>
        (msg.approvalRequired || msg.isApprovalCard) && (!targetApprovalId || msg.approvalId === targetApprovalId)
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

  };



  // Handle Human Approval Gate (Request Changes)

  const handleRequestChanges = async (overrideApprovalId?: string, explicitFeedback?: string) => {

    setSpecApproved(false);
    setIsSubmitting(true);
    setIsWorkflowRunning(true);
    setStreamStatus("running");

    const feedback = (explicitFeedback || feedbackInput || "").trim() || "Please revise specifications according to requested changes.";

    const targetApprovalId = overrideApprovalId || activeApprovalId;

    // Immediately show revision message in chat
    setMessages((prev) => [
      ...prev.map((m) => (m.approvalRequired || m.isApprovalCard) && (!targetApprovalId || m.approvalId === targetApprovalId)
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

    setShowFeedbackModal(false);

    setFeedbackInput("");

    if (targetApprovalId) {

      try {

        await resolveApproval({

          approval_id: targetApprovalId,

          approved: false,

          comments: feedback,

        });

      } catch (err: any) {
        console.warn("Request changes failed:", err?.message || err);
      }

    }

  };



  return (

    <div className="flex h-screen w-screen bg-[#07090e] text-slate-200 overflow-hidden text-[13px]">

      {/* 1. LEFT-MOST ICON NAVIGATION BAR */}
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

      {/* MAIN CONTAINER */}
      <div className="flex-1 flex flex-col min-w-0 h-full">
        {/* TOP HEADER BAR */}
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
        />

        {/* 3-COLUMN WORKSPACE BODY */}

        <div className="flex-1 flex min-h-0 divide-x divide-slate-800/70">

          {/* COLUMN 1: LEFT SIDEBAR */}
          <ProjectSidebar
            projects={projects}
            selectedProject={selectedProject}
            agentToggles={agentToggles}
            onSelectProject={handleSelectProject}
            onDeleteProject={handleDeleteProject}
            onCreateProject={handleCreateProject}
            onOpenConfigModal={() => setShowConfigModal(true)}
          />



          {/* COLUMN 2: CENTER CHAT */}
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

          {/* COLUMN 3: RIGHT PANEL */}

          <div className="w-96 shrink-0 flex flex-col bg-[#0a0d15] overflow-hidden">

            <div className="h-10 shrink-0 border-b border-slate-800/80 flex items-center justify-between px-2 text-[12px]">

              <div className="flex items-center gap-1">

                <button

                  onClick={() => setActiveTab("artifacts")}

                  className={`px-3 py-1.5 rounded-md font-medium transition ${

                    activeTab === "artifacts"

                      ? "bg-[#141b2b] text-cyan-400 border border-cyan-500/30"

                      : "text-slate-400 hover:text-slate-200"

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

                  className={`px-3 py-1.5 rounded-md font-medium transition ${

                    activeTab === "diff"

                      ? "bg-[#141b2b] text-cyan-400 border border-cyan-500/30"

                      : "text-slate-400 hover:text-slate-200"

                  }`}

                >

                  Code Diff

                </button>

                <button

                  onClick={() => setActiveTab("tests")}

                  className={`px-3 py-1.5 rounded-md font-medium transition ${

                    activeTab === "tests"

                      ? "bg-[#141b2b] text-cyan-400 border border-cyan-500/30"

                      : "text-slate-400 hover:text-slate-200"

                  }`}

                >

                  Test Results

                </button>

                <button

                  onClick={() => setActiveTab("security")}

                  className={`px-3 py-1.5 rounded-md font-medium transition ${

                    activeTab === "security"

                      ? "bg-[#141b2b] text-cyan-400 border border-cyan-500/30"

                      : "text-slate-400 hover:text-slate-200"

                  }`}

                >

                  Security

                </button>

                <button

                  onClick={() => setActiveTab("telemetry")}

                  className={`px-3 py-1.5 rounded-md font-medium transition ${

                    activeTab === "telemetry"

                      ? "bg-[#141b2b] text-amber-400 border border-amber-500/30"

                      : "text-slate-400 hover:text-slate-200"

                  }`}

                >

                  Telemetry

                </button>

              </div>



              {selectedProject && (

                <a

                  href={getProjectDownloadUrl(selectedProject.id)}

                  download

                  title="Download Project ZIP"

                  className="p-1.5 rounded-lg text-slate-400 hover:text-cyan-400 hover:bg-slate-800/60 transition"

                >

                  <Download className="h-4 w-4" />

                </a>

              )}

            </div>



            {/* Panel Content */}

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

    </div>

  );

}

