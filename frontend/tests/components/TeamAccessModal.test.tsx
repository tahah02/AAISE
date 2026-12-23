import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TeamAccessModal } from "@/components/auth/TeamAccessModal";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    fetchUsers: vi.fn(),
    createUser: vi.fn(),
    fetchProjectMembers: vi.fn(),
    assignProjectMember: vi.fn(),
    removeProjectMember: vi.fn(),
  };
});

const adminUser: api.AuthUser = {
  id: "u-admin",
  username: "admin1",
  email: "admin@ex.com",
  role: "ADMIN",
  is_active: true,
};

const devUser: api.AuthUser = {
  id: "u-dev",
  username: "dev1",
  email: "dev1@ex.com",
  role: "DEVELOPER",
  is_active: true,
};

const sampleProject: api.ProjectItem = {
  id: "proj-1",
  name: "PaymentsAPI",
  target_framework: "python",
  status: "ACTIVE",
};

describe("TeamAccessModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchUsers).mockResolvedValue([adminUser, devUser]);
    vi.mocked(api.fetchProjectMembers).mockResolvedValue([]);
  });

  it("allows ADMIN to create a new platform user", async () => {
    vi.mocked(api.createUser).mockResolvedValue({
      id: "u-view",
      username: "view1",
      email: "view1@ex.com",
      role: "VIEWER",
      is_active: true,
    });

    render(
      <TeamAccessModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={adminUser}
        selectedProject={sampleProject}
      />
    );

    fireEvent.click(await screen.findByRole("button", { name: /Platform Users/i }));
    fireEvent.change(screen.getByPlaceholderText(/Username/i), { target: { value: "view1" } });
    fireEvent.change(screen.getByPlaceholderText(/Email/i), { target: { value: "view1@ex.com" } });
    fireEvent.change(screen.getByPlaceholderText(/Password/i), { target: { value: "ViewerPass123!" } });
    fireEvent.click(screen.getByRole("button", { name: /Create User/i }));

    expect(await screen.findByText(/User "view1" \(VIEWER\) created/i)).toBeInTheDocument();
    expect(api.createUser).toHaveBeenCalledTimes(1);
  });

  it("assigns a user to the selected project", async () => {
    vi.mocked(api.assignProjectMember).mockResolvedValue({
      project_id: "proj-1",
      user_id: "u-admin",
      role: "DEVELOPER",
    });

    render(
      <TeamAccessModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={adminUser}
        selectedProject={sampleProject}
      />
    );

    const assignBtn = await screen.findByRole("button", { name: /^Assign$/i });
    fireEvent.click(assignBtn);

    await waitFor(() => {
      expect(api.assignProjectMember).toHaveBeenCalledWith("proj-1", "u-admin", "DEVELOPER");
    });
  });

  it("removes an existing project member", async () => {
    vi.mocked(api.fetchProjectMembers).mockResolvedValue([
      {
        project_id: "proj-1",
        user_id: "u-dev",
        username: "dev1",
        email: "dev1@ex.com",
        role: "DEVELOPER",
      },
    ]);
    vi.mocked(api.removeProjectMember).mockResolvedValue();

    render(
      <TeamAccessModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={adminUser}
        selectedProject={sampleProject}
      />
    );

    const removeBtn = await screen.findByTitle("Remove dev1");
    fireEvent.click(removeBtn);

    await waitFor(() => {
      expect(api.removeProjectMember).toHaveBeenCalledWith("proj-1", "u-dev");
    });
  });

  it("surfaces backend 403 PermissionError inline", async () => {
    vi.mocked(api.fetchUsers).mockRejectedValue(new api.PermissionError("Insufficient role permissions."));

    render(
      <TeamAccessModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={devUser}
        selectedProject={sampleProject}
      />
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("Insufficient role permissions.");
  });
});
