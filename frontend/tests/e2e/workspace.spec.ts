import { expect, test, type Page } from "@playwright/test";

interface MockState {
  projects: Array<{ id: string; name: string; target_framework: string; status: string }>;
  messages: Array<Record<string, unknown>>;
  artifacts: Array<{ id: string; file_name: string; file_path: string; file_type: string }>;
  users: Array<{ id: string; username: string; email: string; role: string; is_active: boolean }>;
  members: Array<{ project_id: string; user_id: string; username: string; email: string; role: string }>;
  toggles: { agent1: boolean; agent2: boolean; agent3: boolean; agent4: boolean; agent5: boolean };
  approvalResolved: boolean;
}

async function setupMockBackend(page: Page, initial?: Partial<MockState>): Promise<MockState> {
  const state: MockState = {
    projects: initial?.projects ?? [
      { id: "proj-1", name: "StarterApp", target_framework: "python", status: "ACTIVE" },
    ],
    messages: initial?.messages ?? [],
    artifacts: initial?.artifacts ?? [
      { id: "a1", file_name: "TECHNICAL_DESIGN.md", file_path: "docs/TECHNICAL_DESIGN.md", file_type: "TECHNICAL_DESIGN" },
    ],
    users: initial?.users ?? [
      { id: "u-admin", username: "admin1", email: "admin1@example.com", role: "ADMIN", is_active: true },
    ],
    members: initial?.members ?? [],
    toggles: initial?.toggles ?? { agent1: true, agent2: true, agent3: true, agent4: true, agent5: true },
    approvalResolved: false,
  };

  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();

    if (path === "/api/v1/auth/status") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          auth_enabled: true,
          needs_bootstrap: false,
          requires_bootstrap_secret: false,
        }),
      });
    }

    if (path === "/api/v1/auth/login" && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          access_token: "e2e-mock-jwt-token",
          token_type: "bearer",
          user: state.users[0],
        }),
      });
    }

    if (path === "/api/v1/auth/me") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(state.users[0]),
      });
    }

    if (path === "/api/v1/auth/users" && method === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(state.users),
      });
    }

    if (path === "/api/v1/auth/users" && method === "POST") {
      const body = req.postDataJSON() as { username: string; email: string; role: string };
      const created = {
        id: `u-${state.users.length + 1}`,
        username: body.username,
        email: body.email,
        role: body.role,
        is_active: true,
      };
      state.users.push(created);
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
    }

    if (path === "/api/v1/auth/sse-ticket" && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ticket: "e2e-one-time-ticket", expires_in_seconds: 60 }),
      });
    }

    if (path === "/api/v1/projects" && method === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(state.projects) });
    }

    if (path === "/api/v1/projects" && method === "POST") {
      const body = req.postDataJSON() as { name: string };
      const proj = { id: `proj-${state.projects.length + 1}`, name: body.name, target_framework: "python", status: "ACTIVE" };
      state.projects.unshift(proj);
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(proj) });
    }

    if (path.endsWith("/members") && method === "GET") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(state.members) });
    }

    if (path.endsWith("/members") && method === "POST") {
      const body = req.postDataJSON() as { user_id: string; role: string };
      const user = state.users.find((u) => u.id === body.user_id) || state.users[0];
      state.members.push({
        project_id: state.projects[0].id,
        user_id: user.id,
        username: user.username,
        email: user.email,
        role: body.role,
      });
      return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    }

    if (path.endsWith("/agents") && method === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ project_id: state.projects[0]?.id ?? "proj-1", agents: [], toggles: state.toggles }),
      });
    }

    if (path.endsWith("/agents") && method === "PUT") {
      const body = req.postDataJSON() as { toggles?: MockState["toggles"] };
      if (body.toggles) state.toggles = body.toggles;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ project_id: state.projects[0]?.id ?? "proj-1", agents: [], toggles: state.toggles }),
      });
    }

    if (path.endsWith("/messages")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ run_id: "run-1", run_status: "COMPLETED", messages: state.messages }),
      });
    }

    if (path.endsWith("/artifacts")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(state.artifacts) });
    }

    if (path.endsWith("/branches")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ branches: ["main"], current_branch: "main" }) });
    }

    if (path.endsWith("/diff")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ diff: "+def health(): return {'ok': True}" }) });
    }

    if (path.endsWith("/status")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "STOPPED" }) });
    }

    if (path.endsWith("/stream")) {
      return route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: 'data: {"event":"stream_end","status":"COMPLETED","terminal":true}\n\n',
      });
    }

    if (path === "/api/v1/workflow/approval/resolve" && method === "POST") {
      state.approvalResolved = true;
      state.messages = state.messages.map((m) =>
        m.isApprovalCard ? { ...m, status: "APPROVED", isApproved: true } : m
      );
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ approval_id: "appr-e2e-1", status: "APPROVED" }),
      });
    }

    if (path.startsWith("/api/v1/analytics/")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_projects: state.projects.length,
          total_runs: 1,
          tokens: { total: 1200, prompt: 600, completion: 600, cost_usd: 0.01, invocations: 2, avg_latency_ms: 150, avg_latency_sec: 0.15 },
          qa: { total_runs: 1, passed_runs: 1, failed_runs: 0, total_tests: 4, passed_tests: 4, failed_tests: 0, pass_rate_pct: 100 },
          security: { total_scans: 1, passed_scans: 1, total_findings: 0, critical: 0, high: 0, medium: 0, low: 0 },
          approvals: { total: 1, pending: 0, approved: 1, rejected: 0 },
          test_runs: [],
        }),
      });
    }

    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({}) });
  });

  return state;
}

async function signInAsAdmin(page: Page) {
  await page.goto("/");
  await expect(page.getByText("Sign in to AAISE")).toBeVisible();
  await page.getByPlaceholder("username").fill("admin1");
  await page.getByPlaceholder("••••••••").fill("AdminPassword123!");
  await page.getByRole("button", { name: /Sign In/i }).click();
  await expect(page.getByText("admin1")).toBeVisible();
}

test("Journey 1: Sign in and create a new isolated project", async ({ page }) => {
  await setupMockBackend(page);
  await signInAsAdmin(page);

  await page.getByTitle("Create New Project").click();
  await expect(page.getByText("New Project")).toBeVisible();
  await page.getByPlaceholder(/Project \d+/).fill("PaymentsCore");
  await page.getByRole("button", { name: "Create Project" }).click();

  await expect(page.getByText("PaymentsCore").first()).toBeVisible();
});

test("Journey 2: Review and approve a Human Approval Gate and inspect Code Diff", async ({ page }) => {
  const state = await setupMockBackend(page, {
    messages: [
      {
        id: "m-appr",
        sender: "agent1",
        senderName: "Agent 1: Documentation Reviewer",
        timestamp: "12:00",
        text: "TDD and Test Specifications are ready for approval.",
        approvalRequired: true,
        isApprovalCard: true,
        approvalId: "appr-e2e-1",
        gateType: "SPECIFICATION",
        status: "PENDING",
      },
    ],
  });

  await signInAsAdmin(page);

  await expect(page.getByText("Human Approval Required")).toBeVisible();
  await page.getByRole("button", { name: /Approve & Continue/i }).click();
  await expect(page.getByText("Gate Approved")).toBeVisible();
  expect(state.approvalResolved).toBe(true);

  await page.getByRole("button", { name: "Code Diff", exact: true }).click();
  await expect(page.getByText("+def health(): return {'ok': True}")).toBeVisible();
});

test("Journey 3: Configure multi-agent topology and create a Developer in Team modal", async ({ page }) => {
  const state = await setupMockBackend(page);
  await signInAsAdmin(page);

  await page.getByTitle("Configure Agents & Models").click();
  await expect(page.getByText("Multi-Agent Topology")).toBeVisible();
  await page.getByRole("button", { name: "Toggle Agent 2: Mock Vendor API Developer" }).click();
  await page.getByRole("button", { name: /Save Changes/i }).click();
  expect(state.toggles.agent2).toBe(false);

  await page.getByTitle("Manage Team Users & Project Members").click();
  await expect(page.getByText("Team & Access Control")).toBeVisible();
  await page.getByRole("button", { name: /Platform Users/i }).click();
  await page.getByPlaceholder(/Username/i).fill("dev_e2e");
  await page.getByPlaceholder(/Email/i).fill("dev_e2e@example.com");
  await page.getByPlaceholder(/Password/i).fill("DevPass123!");
  await page.getByRole("button", { name: /Create User/i }).click();

  await expect(page.getByText(/User "dev_e2e"/i)).toBeVisible();
});
