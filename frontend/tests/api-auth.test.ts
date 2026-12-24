import test from "node:test";
import assert from "node:assert/strict";
import {
  API_BASE,
  isTrustedApiUrl,
  PermissionError,
  UnauthorizedError,
  authFetch,
  bootstrapAdmin,
  cancelWorkflow,
  clearAuthToken,
  deleteProject,
  downloadProjectArchive,
  fetchAnalyticsApprovals,
  fetchAnalyticsOverview,
  fetchAnalyticsQAReports,
  fetchAnalyticsSecurity,
  fetchAnalyticsTokens,
  fetchAuthStatus,
  fetchProjectAgents,
  fetchProjectArtifacts,
  fetchProjectBranches,
  fetchProjectDiff,
  fetchProjectFileContent,
  fetchProjectMessages,
  fetchProjectStatus,
  fetchProjects,
  getAuthToken,
  loginUser,
  onUnauthorized,
  resolveApproval,
  setAuthToken,
  startWorkflow,
  subscribeToWorkflowStream,
} from "../lib/api";

class MemoryStorage implements Storage {
  private map = new Map<string, string>();
  get length(): number {
    return this.map.size;
  }
  clear(): void {
    this.map.clear();
  }
  getItem(key: string): string | null {
    return this.map.has(key) ? this.map.get(key)! : null;
  }
  key(index: number): string | null {
    return Array.from(this.map.keys())[index] ?? null;
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
  setItem(key: string, value: string): void {
    this.map.set(key, String(value));
  }
}

interface RecordedFetch {
  url: string;
  headers: Headers;
  method: string;
}

class MockEventSource {
  static openedUrls: string[] = [];
  url: string;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.openedUrls.push(url);
  }
  close(): void {
    this.closed = true;
  }
}

const sessionStore = new MemoryStorage();
const localStore = new MemoryStorage();
(globalThis as Record<string, unknown>).sessionStorage = sessionStore;
(globalThis as Record<string, unknown>).localStorage = localStore;
(globalThis as Record<string, unknown>).EventSource = MockEventSource;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("SSE stream uses fresh one-time ticket per subscription and never puts JWT in URL", async () => {
  sessionStore.clear();
  MockEventSource.openedUrls = [];
  const fakeJwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123";
  setAuthToken(fakeJwt);

  let ticketCounter = 0;
  const recorded: RecordedFetch[] = [];
  (globalThis as Record<string, unknown>).fetch = async (input: string, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    recorded.push({ url: String(input), headers, method: init?.method || "GET" });
    if (String(input).endsWith("/api/v1/auth/sse-ticket")) {
      ticketCounter += 1;
      return jsonResponse({ ticket: `one-time-ticket-${ticketCounter}`, expires_in_seconds: 60 });
    }
    return jsonResponse({});
  };

  const h1 = subscribeToWorkflowStream("run-111", () => {});
  await new Promise((r) => setTimeout(r, 20));
  const h2 = subscribeToWorkflowStream("run-111", () => {});
  await new Promise((r) => setTimeout(r, 20));
  h1.close();
  h2.close();

  assert.equal(MockEventSource.openedUrls.length, 2);
  assert.ok(MockEventSource.openedUrls[0].includes("?ticket=one-time-ticket-1"));
  assert.ok(MockEventSource.openedUrls[1].includes("?ticket=one-time-ticket-2"));
  assert.notEqual(MockEventSource.openedUrls[0], MockEventSource.openedUrls[1]);
  for (const url of MockEventSource.openedUrls) {
    assert.ok(!url.includes(fakeJwt), "Raw JWT must never appear in SSE URL");
  }
  assert.equal(recorded[0].headers.get("Authorization"), `Bearer ${fakeJwt}`);
});

test("Every protected API call sends Bearer token, while external URLs never receive it", async () => {
  sessionStore.clear();
  const token = "eyJtest.payload.sig";
  setAuthToken(token);

  const recorded: RecordedFetch[] = [];
  (globalThis as Record<string, unknown>).fetch = async (input: string, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    recorded.push({ url: String(input), headers, method: init?.method || "GET" });
    if (String(input).endsWith("/download")) {
      return new Response(new Blob(["zip-bytes"]), { status: 200 });
    }
    return jsonResponse([]);
  };

  // Mock DOM + URL for Blob download verification
  const revokedUrls: string[] = [];
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  URL.createObjectURL = () => "blob:mock-archive-url";
  URL.revokeObjectURL = (u: string) => {
    revokedUrls.push(u);
  };
  (globalThis as Record<string, unknown>).document = {
    createElement: () => ({
      href: "",
      download: "",
      click: () => {},
      remove: () => {},
    }),
    body: {
      appendChild: () => {},
    },
  };

  try {
    await fetchProjects();
    await startWorkflow({ project_id: "p1", user_requirement: "build api" });
    await startWorkflow({ project_id: "p1", user_requirement: "brd" }, [new File(["hello"], "brd.txt")]);
    await cancelWorkflow({ runId: "r1" });
    await resolveApproval({ approval_id: "a1", approved: true });
    await fetchAnalyticsOverview("p1");
    await downloadProjectArchive("p1", "DemoProject");
    await authFetch("https://evil.example.com/exfiltrate");

    const apiCalls = recorded.filter((r) => r.url.startsWith(API_BASE) || r.url.startsWith("/"));
    assert.equal(apiCalls.length, 7);
    for (const call of apiCalls) {
      assert.equal(call.headers.get("Authorization"), `Bearer ${token}`, `Missing Bearer on ${call.url}`);
    }

    const externalCall = recorded.find((r) => r.url === "https://evil.example.com/exfiltrate");
    assert.ok(externalCall);
    assert.equal(externalCall!.headers.get("Authorization"), null, "External URL must NEVER receive Bearer token");

    assert.deepEqual(revokedUrls, ["blob:mock-archive-url"]);
  } finally {
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
    delete (globalThis as Record<string, unknown>).document;
  }
});

test("Invalid API URL values are rejected without crashing", () => {
  assert.equal(isTrustedApiUrl(undefined), false);
  assert.equal(isTrustedApiUrl(null), false);
  assert.equal(isTrustedApiUrl("   "), false);
});

test("Public login 401 returns inline error without firing onUnauthorized; protected 401 clears session", async () => {
  sessionStore.clear();
  setAuthToken("existing-token");

  let unauthorizedCount = 0;
  const unsub = onUnauthorized(() => {
    unauthorizedCount += 1;
  });

  try {
    (globalThis as Record<string, unknown>).fetch = async (input: string, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      if (String(input).endsWith("/api/v1/auth/status")) {
        assert.equal(headers.get("Authorization"), null);
        return jsonResponse({ auth_enabled: true, needs_bootstrap: false });
      }
      if (String(input).endsWith("/api/v1/auth/login")) {
        assert.equal(headers.get("Authorization"), null);
        return jsonResponse({ detail: "Invalid username or password." }, 401);
      }
      return jsonResponse({ detail: "Token expired" }, 401);
    };

    const st = await fetchAuthStatus();
    assert.equal(st.auth_enabled, true);

    await assert.rejects(
      () => loginUser({ username: "bad", password: "wrong" }),
      (err: unknown) => err instanceof UnauthorizedError && err.message.includes("Invalid username")
    );
    assert.equal(unauthorizedCount, 0, "Failed public login must NOT trigger onUnauthorized loop");
    assert.equal(getAuthToken(), "existing-token");

    // Protected 401 MUST clear token, notify UI, and reject with UnauthorizedError
    await assert.rejects(
      () => fetchProjects(),
      (err: unknown) => err instanceof UnauthorizedError
    );
    assert.equal(getAuthToken(), null);
    assert.equal(unauthorizedCount, 1);
  } finally {
    unsub();
    clearAuthToken();
  }
});

test("Protected 403 throws PermissionError (no fake success) and bootstrap secret is never stored", async () => {
  sessionStore.clear();
  localStore.clear();
  setAuthToken("viewer-token");

  const secretValue = "super-secret-bootstrap-header-value";
  let seenBootstrapHeader: string | null = null;

  (globalThis as Record<string, unknown>).fetch = async (input: string, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    if (String(input).endsWith("/api/v1/auth/bootstrap")) {
      seenBootstrapHeader = headers.get("X-Bootstrap-Secret");
      return jsonResponse({
        access_token: "admin-jwt-token",
        token_type: "bearer",
        user: { id: "u1", username: "admin", email: "a@b.com", role: "ADMIN", is_active: true },
      }, 201);
    }
    return jsonResponse({ detail: "Insufficient permissions for role 'VIEWER'." }, 403);
  };

  await assert.rejects(
    () => deleteProject("proj-1"),
    (err: unknown) => err instanceof PermissionError && err.status === 403
  );

  // Every protected read helper MUST throw PermissionError on 403 (never return fake [], null, or STOPPED)
  const readCalls: Array<() => Promise<unknown>> = [
    () => fetchProjects(),
    () => fetchProjectStatus("proj-1"),
    () => fetchProjectArtifacts("proj-1"),
    () => fetchProjectBranches("proj-1"),
    () => fetchProjectDiff("proj-1"),
    () => fetchProjectFileContent("proj-1", "README.md"),
    () => fetchProjectMessages("proj-1"),
    () => fetchProjectAgents("proj-1"),
    () => fetchAnalyticsOverview("proj-1"),
    () => fetchAnalyticsTokens("proj-1"),
    () => fetchAnalyticsQAReports("proj-1"),
    () => fetchAnalyticsSecurity("proj-1"),
    () => fetchAnalyticsApprovals("proj-1"),
  ];
  for (const call of readCalls) {
    await assert.rejects(
      call,
      (err: unknown) => err instanceof PermissionError && err.status === 403
    );
  }

  await bootstrapAdmin({
    username: "admin",
    email: "a@b.com",
    password: "StrongPassword123!",
    bootstrapSecret: secretValue,
  });

  assert.equal(seenBootstrapHeader, secretValue);
  assert.equal(getAuthToken(), "admin-jwt-token");
  for (let i = 0; i < sessionStore.length; i += 1) {
    const k = sessionStore.key(i)!;
    assert.ok(!String(sessionStore.getItem(k)).includes(secretValue), "Bootstrap secret must never be stored in sessionStorage");
  }
  for (let i = 0; i < localStore.length; i += 1) {
    const k = localStore.key(i)!;
    assert.ok(!String(localStore.getItem(k)).includes(secretValue), "Bootstrap secret must never be stored in localStorage");
  }
});
