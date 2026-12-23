import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AgentConfigModal } from "@/components/AgentConfigModal";

describe("AgentConfigModal", () => {
  const defaultToggles = {
    agent1: true,
    agent2: true,
    agent3: true,
    agent4: true,
    agent5: true,
  };

  it("renders nothing when isOpen is false", () => {
    const { container } = render(
      <AgentConfigModal
        isOpen={false}
        onClose={vi.fn()}
        agentToggles={defaultToggles}
        onSave={vi.fn()}
      />
    );
    expect(container.firstChild).toBeNull();
  });

  it("renders all five agents when open", () => {
    render(
      <AgentConfigModal
        isOpen={true}
        onClose={vi.fn()}
        agentToggles={defaultToggles}
        onSave={vi.fn()}
      />
    );
    expect(screen.getByText("Multi-Agent Topology")).toBeInTheDocument();
    expect(screen.getByText("Agent 1: Documentation Reviewer")).toBeInTheDocument();
    expect(screen.getByText("Agent 2: Mock Vendor API Developer")).toBeInTheDocument();
    expect(screen.getByText("Agent 3: Main Coding Agent")).toBeInTheDocument();
    expect(screen.getByText("Agent 4: Independent QA Engineer")).toBeInTheDocument();
    expect(screen.getByText("Agent 5: Security Reviewer")).toBeInTheDocument();
  });

  it("toggles Agent 2 and saves updated topology", () => {
    const onSave = vi.fn();
    const onClose = vi.fn();
    render(
      <AgentConfigModal
        isOpen={true}
        onClose={onClose}
        agentToggles={defaultToggles}
        onSave={onSave}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "Toggle Agent 2: Mock Vendor API Developer" }));
    fireEvent.click(screen.getByRole("button", { name: /Save Changes/i }));
    expect(onSave).toHaveBeenCalledWith({
      agent1: true,
      agent2: false,
      agent3: true,
      agent4: true,
      agent5: true,
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes without calling onSave when Cancel is clicked", () => {
    const onSave = vi.fn();
    const onClose = vi.fn();
    render(
      <AgentConfigModal
        isOpen={true}
        onClose={onClose}
        agentToggles={defaultToggles}
        onSave={onSave}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /Cancel/i }));
    expect(onSave).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
