import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "@/components/chat/ApprovalCard";
import type { ChatMessage } from "@/components/chat/types";

const baseMessage: ChatMessage = {
  id: "msg-1",
  sender: "agent1",
  senderName: "Agent 1",
  timestamp: "10:00",
  text: "Please review Technical Design Document.",
  approvalRequired: true,
  isApprovalCard: true,
  approvalId: "appr-123",
  gateType: "SPECIFICATION",
  status: "PENDING",
};

describe("ApprovalCard", () => {
  it("renders pending gate label and prompt text", () => {
    render(
      <ApprovalCard
        message={baseMessage}
        index={0}
        onApprove={vi.fn()}
        onRequestChanges={vi.fn()}
      />
    );
    expect(screen.getByText("Human Approval Required")).toBeInTheDocument();
    expect(screen.getByText("Specification Review")).toBeInTheDocument();
    expect(screen.getByText("Please review Technical Design Document.")).toBeInTheDocument();
  });

  it("invokes onApprove with exact approvalId", () => {
    const onApprove = vi.fn();
    render(
      <ApprovalCard
        message={baseMessage}
        index={0}
        onApprove={onApprove}
        onRequestChanges={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /Approve & Continue/i }));
    expect(onApprove).toHaveBeenCalledWith("appr-123");
  });

  it("opens feedback box and submits revision comments via onRequestChanges", () => {
    const onRequestChanges = vi.fn();
    render(
      <ApprovalCard
        message={baseMessage}
        index={0}
        onApprove={vi.fn()}
        onRequestChanges={onRequestChanges}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /Request Changes/i }));
    const textarea = screen.getByRole("textbox");
    fireEvent.change(textarea, { target: { value: "Add pagination to GET /users" } });
    fireEvent.click(screen.getByRole("button", { name: /Submit Revisions/i }));
    expect(onRequestChanges).toHaveBeenCalledWith("appr-123", "Add pagination to GET /users");
  });

  it("renders compact approved state when status is APPROVED", () => {
    render(
      <ApprovalCard
        message={{ ...baseMessage, status: "APPROVED", isApproved: true }}
        index={0}
        onApprove={vi.fn()}
        onRequestChanges={vi.fn()}
      />
    );
    expect(screen.getByText("Gate Approved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve & Continue/i })).not.toBeInTheDocument();
  });

  it("renders revisions requested state when status is REJECTED", () => {
    render(
      <ApprovalCard
        message={{ ...baseMessage, status: "REJECTED", gateType: "DEVELOPMENT" }}
        index={0}
        onApprove={vi.fn()}
        onRequestChanges={vi.fn()}
      />
    );
    expect(screen.getByText("Revisions Requested")).toBeInTheDocument();
    expect(screen.getByText(/Agent 3 \(Main Coding Agent\)/i)).toBeInTheDocument();
  });
});
