import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChatPanel } from "@/components/chat/ChatPanel";
import type { ChatMessage } from "@/components/chat/types";
import { TopHeader } from "@/components/layout/TopHeader";
import { ProjectSidebar } from "@/components/sidebar/ProjectSidebar";
import type { ProjectItem } from "@/lib/api";

const sampleProjects: ProjectItem[] = [
  { id: "p1", name: "CoreLedger", target_framework: "python", status: "ACTIVE" },
  { id: "p2", name: "CardPortal", target_framework: "dotnet", status: "ACTIVE" },
];

function renderChatPanel(overrides: Partial<React.ComponentProps<typeof ChatPanel>> = {}) {
  const defaultProps: React.ComponentProps<typeof ChatPanel> = {
    messages: [],
    streamStatus: "ready",
    isSubmitting: false,
    isWorkflowRunning: false,
    isCancelling: false,
    inputMessage: "",
    setInputMessage: vi.fn(),
    attachedFiles: [],
    setAttachedFiles: vi.fn(),
    agentToggles: { agent2: true, agent4: true, agent5: true },
    currentActiveAgent: { id: "auto", name: "Auto (All Agents)", color: "text-cyan-400" },
    setSelectedAgent: vi.fn(),
    gitPushUrl: "",
    setGitPushUrl: vi.fn(),
    isPushingGit: false,
    mockGitPushUrl: "",
    setMockGitPushUrl: vi.fn(),
    isPushingMockGit: false,
    hasMockRepo: false,
    hasTddOrArtifacts: false,
    onSendMessage: vi.fn(),
    onCancelWorkflow: vi.fn(),
    onClearMessages: vi.fn(),
    onApprove: vi.fn(),
    onRequestChanges: vi.fn(),
    onQuickGitPush: vi.fn(),
    onSubmitClarification: vi.fn(),
  };
  return render(<ChatPanel {...defaultProps} {...overrides} />);
}

describe("ChatPanel, TopHeader, and ProjectSidebar", () => {
  it("renders user message and embedded ApprovalCard inside ChatPanel", () => {
    const messages: ChatMessage[] = [
      { id: "m1", sender: "user", senderName: "You", timestamp: "09:00", text: "Build an invoice API" },
      {
        id: "m2",
        sender: "agent1",
        senderName: "Agent 1",
        timestamp: "09:01",
        text: "TDD ready for approval",
        isApprovalCard: true,
        approvalRequired: true,
        approvalId: "ap-99",
        gateType: "SPECIFICATION",
        status: "PENDING",
      },
    ];
    const onApprove = vi.fn();
    renderChatPanel({ messages, onApprove });

    expect(screen.getByText("Build an invoice API")).toBeInTheDocument();
    expect(screen.getByText("Human Approval Required")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Approve & Continue/i }));
    expect(onApprove).toHaveBeenCalledWith("ap-99");
  });

  it("submits chat message via onSendMessage", () => {
    const onSendMessage = vi.fn((e?: React.FormEvent) => e?.preventDefault());
    renderChatPanel({ inputMessage: "Create payments microservice", onSendMessage });

    const submitBtn = screen.getByTitle("Send message or build request");
    fireEvent.click(submitBtn);
    expect(onSendMessage).toHaveBeenCalledTimes(1);
  });

  it("shows Cancel button while workflow is running and triggers onCancelWorkflow", () => {
    const onCancelWorkflow = vi.fn();
    renderChatPanel({ isWorkflowRunning: true, onCancelWorkflow });

    const stopBtn = screen.getByTitle("Stop / Cancel running workflow execution");
    fireEvent.click(stopBtn);
    expect(onCancelWorkflow).toHaveBeenCalledTimes(1);
  });

  it("TopHeader shows user badge, Team, and Sign Out for ADMIN and hides Configure for VIEWER", () => {
    const onOpenTeamModal = vi.fn();
    const onSignOut = vi.fn();
    const { rerender } = render(
      <TopHeader
        projects={sampleProjects}
        selectedProject={sampleProjects[0]}
        onSelectProject={vi.fn()}
        onCreateProject={vi.fn()}
        onOpenConfigModal={vi.fn()}
        onOpenAnalyticsModal={vi.fn()}
        quickTelemetry={null}
        isRunning={false}
        runningPort={null}
        runningUrl={null}
        isStartingRun={false}
        onRunProject={vi.fn()}
        onStopProject={vi.fn()}
        authEnabled={true}
        currentUser={{ id: "1", username: "admin1", email: "a@ex.com", role: "ADMIN", is_active: true }}
        onSignOut={onSignOut}
        onOpenTeamModal={onOpenTeamModal}
        canCreateProject={true}
        canConfigureAgents={true}
      />
    );

    expect(screen.getByText("admin1")).toBeInTheDocument();
    expect(screen.getByText("ADMIN")).toBeInTheDocument();
    fireEvent.click(screen.getByTitle("Manage Team Users & Project Members"));
    expect(onOpenTeamModal).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByTitle("Sign Out"));
    expect(onSignOut).toHaveBeenCalledTimes(1);

    rerender(
      <TopHeader
        projects={sampleProjects}
        selectedProject={sampleProjects[0]}
        onSelectProject={vi.fn()}
        onCreateProject={vi.fn()}
        onOpenConfigModal={vi.fn()}
        onOpenAnalyticsModal={vi.fn()}
        quickTelemetry={null}
        isRunning={false}
        runningPort={null}
        runningUrl={null}
        isStartingRun={false}
        onRunProject={vi.fn()}
        onStopProject={vi.fn()}
        authEnabled={true}
        currentUser={{ id: "2", username: "viewer1", email: "v@ex.com", role: "VIEWER", is_active: true }}
        onSignOut={onSignOut}
        onOpenTeamModal={onOpenTeamModal}
        canCreateProject={false}
        canConfigureAgents={false}
      />
    );

    expect(screen.queryByTitle("Configure Agents & Models")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Manage Team Users & Project Members")).not.toBeInTheDocument();
  });

  it("ProjectSidebar selects projects and respects role guards for create and delete", () => {
    const onSelectProject = vi.fn();
    render(
      <ProjectSidebar
        projects={sampleProjects}
        selectedProject={sampleProjects[0]}
        agentToggles={{ agent2: true, agent4: false, agent5: true }}
        onSelectProject={onSelectProject}
        onDeleteProject={vi.fn()}
        onCreateProject={vi.fn()}
        onOpenConfigModal={vi.fn()}
        canCreateProject={false}
        canDeleteProject={false}
        canConfigureAgents={false}
      />
    );

    fireEvent.click(screen.getByText("CardPortal"));
    expect(onSelectProject).toHaveBeenCalledWith(sampleProjects[1]);
    expect(screen.queryByTitle("Create New Project")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Delete CoreLedger")).not.toBeInTheDocument();
  });
});
