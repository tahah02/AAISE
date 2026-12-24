import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LoginGate } from "@/components/auth/LoginGate";
import * as api from "@/lib/api";

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    fetchAuthStatus: vi.fn(),
    fetchCurrentUser: vi.fn(),
    bootstrapAdmin: vi.fn(),
    loginUser: vi.fn(),
    getAuthToken: vi.fn(),
    clearAuthToken: vi.fn(),
  };
});

describe("LoginGate", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getAuthToken).mockReturnValue(null);
  });

  it("renders workspace directly when auth_enabled is false", async () => {
    vi.mocked(api.fetchAuthStatus).mockResolvedValue({
      auth_enabled: false,
      needs_bootstrap: false,
      requires_bootstrap_secret: false,
    });

    render(
      <LoginGate>
        {({ authEnabled }) => <div>Workspace Ready ({String(authEnabled)})</div>}
      </LoginGate>
    );

    expect(await screen.findByText("Workspace Ready (false)")).toBeInTheDocument();
  });

  it("renders bootstrap form without Bootstrap Secret field when requires_bootstrap_secret is false", async () => {
    vi.mocked(api.fetchAuthStatus).mockResolvedValue({
      auth_enabled: true,
      needs_bootstrap: true,
      requires_bootstrap_secret: false,
    });

    render(<LoginGate>{() => <div>Workspace</div>}</LoginGate>);

    expect(await screen.findByText("Initialize AAISE Administrator")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Enter server bootstrap secret")).not.toBeInTheDocument();
  });

  it("shows Bootstrap Secret field when requires_bootstrap_secret is true", async () => {
    vi.mocked(api.fetchAuthStatus).mockResolvedValue({
      auth_enabled: true,
      needs_bootstrap: true,
      requires_bootstrap_secret: true,
    });

    render(<LoginGate>{() => <div>Workspace</div>}</LoginGate>);

    expect(await screen.findByPlaceholderText("Enter server bootstrap secret")).toBeInTheDocument();
  });

  it("displays inline error when sign-in fails with invalid credentials", async () => {
    vi.mocked(api.fetchAuthStatus).mockResolvedValue({
      auth_enabled: true,
      needs_bootstrap: false,
      requires_bootstrap_secret: false,
    });
    vi.mocked(api.loginUser).mockRejectedValue(new api.UnauthorizedError("Invalid username or password."));

    render(<LoginGate>{() => <div>Workspace</div>}</LoginGate>);

    expect(await screen.findByText("Sign in to AAISE")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("username"), { target: { value: "alice" } });
    fireEvent.change(screen.getByPlaceholderText("••••••••"), { target: { value: "wrongpass" } });
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
  });

  it("renders workspace after successful login and signs out back to login screen", async () => {
    vi.mocked(api.fetchAuthStatus).mockResolvedValue({
      auth_enabled: true,
      needs_bootstrap: false,
      requires_bootstrap_secret: false,
    });
    vi.mocked(api.loginUser).mockResolvedValue({
      access_token: "jwt-token",
      token_type: "bearer",
      user: { id: "u1", username: "admin1", email: "a@ex.com", role: "ADMIN", is_active: true },
    });

    render(
      <LoginGate>
        {({ user, signOut }) => (
          <div>
            <span>Signed in: {user?.username}</span>
            <button onClick={signOut}>Logout</button>
          </div>
        )}
      </LoginGate>
    );

    expect(await screen.findByText("Sign in to AAISE")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("username"), { target: { value: "admin1" } });
    fireEvent.change(screen.getByPlaceholderText("••••••••"), { target: { value: "Secret123!" } });
    fireEvent.click(screen.getByRole("button", { name: /Sign In/i }));

    expect(await screen.findByText("Signed in: admin1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Logout" }));
    await waitFor(() => {
      expect(screen.getByText("Sign in to AAISE")).toBeInTheDocument();
    });
  });
});
