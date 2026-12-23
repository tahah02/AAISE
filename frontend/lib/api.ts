import type { ChatMessage } from "@/components/chat/types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ||
  (process.env.NODE_ENV === "production" ? "" : "http://localhost:8081");

const AUTH_TOKEN_STORAGE_KEY = "aaise_access_token";

export type UserRole = "ADMIN" | "ARCHITECT" | "DEVELOPER" | "VIEWER";

export interface AuthUser {
  id: string;
  username: string;
  email: string;
  role: UserRole;
  is_active: boolean;
}

export interface AuthStatusResponse {
  auth_enabled: boolean;
  needs_bootstrap: boolean;
  requires_bootstrap_secret?: boolean;
}

export interface ProjectMemberItem {
  project_id: string;
  user_id: string;
  username: string;
  email: string;
  role: UserRole;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export class PermissionError extends Error {
  readonly status = 403;
  constructor(message: string) {
    super(message);
    this.name = "PermissionError";
  }
}

export class UnauthorizedError extends Error {
  readonly status = 401;
  constructor(message: string) {
    super(message);
    this.name = "UnauthorizedError";
  }
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  unauthorizedListeners.forEach((listener) => {
    try {
      listener();
    } catch {
      // Ignore subscriber errors
    }
  });
}

function getSessionStorageSafe(): Storage | null {
  if (typeof globalThis === "undefined") return null;
  try {
    return (globalThis as { sessionStorage?: Storage }).sessionStorage ?? null;
  } catch {
    return null;
  }
}

export function getAuthToken(): string | null {
  const storage = getSessionStorageSafe();
  if (!storage) return null;
  try {
    return storage.getItem(AUTH_TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string): void {
  const storage = getSessionStorageSafe();
  if (!storage) return;
  try {
    storage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
  } catch {
    // Ignore storage quota/disabled errors
  }
}

export function clearAuthToken(): void {
  const storage = getSessionStorageSafe();
  if (!storage) return;
  try {
    storage.removeItem(AUTH_TOKEN_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function isTrustedApiUrl(url: string): boolean {
  const trimmed = url.trim();
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return true;
  }
  try {
    const parsed = new URL(trimmed);
    if (API_BASE) {
      try {
        if (parsed.origin === new URL(API_BASE).origin) {
          return true;
        }
      } catch {
        // Ignore malformed API_BASE
      }
    }
    if (typeof window !== "undefined" && window.location?.origin) {
      if (parsed.origin === window.location.origin) {
        return true;
      }
    }
    return false;
  } catch {
    return false;
  }
}

export interface AuthFetchInit extends RequestInit {
  skipAuth?: boolean;
}

export async function authFetch(input: string, init?: AuthFetchInit): Promise<Response> {
  const { skipAuth = false, headers: rawHeaders, ...restInit } = init || {};
  const headers = new Headers(rawHeaders);

  if (!skipAuth && isTrustedApiUrl(input)) {
    const token = getAuthToken();
    if (token && !headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  const res = await fetch(input, { ...restInit, headers });

  if (res.status === 401 && !skipAuth) {
    clearAuthToken();
    notifyUnauthorized();
  }

  return res;
}

async function extractErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (body && typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    const txt = await res.text().catch(() => "");
    if (txt.trim()) return txt;
  }
  return fallback;
}

export async function fetchAuthStatus(): Promise<AuthStatusResponse> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/status`, { skipAuth: true });
  if (!res.ok) {
    throw new Error(await extractErrorDetail(res, "Failed to check authentication status."));
  }
  return res.json();
}

export async function bootstrapAdmin(params: {
  username: string;
  email: string;
  password: string;
  bootstrapSecret?: string;
}): Promise<AuthTokenResponse> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const secret = (params.bootstrapSecret || "").trim();
  if (secret) {
    headers["X-Bootstrap-Secret"] = secret;
  }
  const res = await authFetch(`${API_BASE}/api/v1/auth/bootstrap`, {
    method: "POST",
    headers,
    skipAuth: true,
    body: JSON.stringify({
      username: params.username.trim(),
      email: params.email.trim(),
      password: params.password,
    }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Administrator bootstrap failed.");
    if (res.status === 403) throw new PermissionError(detail);
    throw new Error(detail);
  }
  const data: AuthTokenResponse = await res.json();
  setAuthToken(data.access_token);
  return data;
}

export async function loginUser(params: {
  username: string;
  password: string;
}): Promise<AuthTokenResponse> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    skipAuth: true,
    body: JSON.stringify({
      username: params.username.trim(),
      password: params.password,
    }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Invalid username or password.");
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  const data: AuthTokenResponse = await res.json();
  setAuthToken(data.access_token);
  return data;
}

export async function fetchCurrentUser(): Promise<AuthUser | null> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/me`);
  if (!res.ok) return null;
  return res.json();
}

export async function issueSseTicket(workflowRunId: string): Promise<string> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/sse-ticket`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workflow_run_id: workflowRunId }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to issue SSE ticket.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  const data = await res.json();
  return String(data.ticket || "");
}

export async function fetchUsers(): Promise<AuthUser[]> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/users`);
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to load users.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  return res.json();
}

export async function createUser(params: {
  username: string;
  email: string;
  password: string;
  role: UserRole;
}): Promise<AuthUser> {
  const res = await authFetch(`${API_BASE}/api/v1/auth/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: params.username.trim(),
      email: params.email.trim(),
      password: params.password,
      role: params.role,
    }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to create user.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  return res.json();
}

export async function fetchProjectMembers(projectId: string): Promise<ProjectMemberItem[]> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/members`);
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to load project members.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  return res.json();
}

export async function assignProjectMember(
  projectId: string,
  userId: string,
  role: UserRole
): Promise<{ project_id: string; user_id: string; role: string }> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/members`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id: userId, role }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to assign project member.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  return res.json();
}

export async function removeProjectMember(projectId: string, userId: string): Promise<void> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/members/${userId}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to remove project member.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
}

export interface ProjectItem {
  id: string;
  name: string;
  description?: string;
  target_framework: string;
  status: string;
  current_branch?: string;
  workspace_path?: string;
}

export interface ArtifactItem {
  id: string;
  file_name?: string;
  file_path: string;
  file_type: string;
  content?: string;
  created_at?: string;
}

export interface WorkflowStartRequest {
  project_id?: string;
  project_name?: string;
  user_requirement: string;
  target_agent?: string;
}

export interface WorkflowStartResponse {
  workflow_run_id?: string;
  project_id?: string;
  status: string;
  message: string;
  is_greeting?: boolean;
  assistant_reply?: string;
}

export interface ResolveApprovalRequest {
  approval_id?: string;
  project_id?: string;
  approved: boolean;
  comments?: string;
}

export interface ResolveApprovalResponse {
  approval_id: string;
  status: string;
  reviewer_comments?: string;
}

export interface BackendChatMessage {
  id: string;
  sender: "user" | "assistant" | "agent1" | "agent3";
  sender_name: string;
  text: string;
  timestamp: string;
  approval_required?: boolean;
  approval_id?: string;
  specs_ready?: boolean;
  agent3_tasks?: { label: string; status: "pending" | "in_progress" | "done" | "failed" }[];
  agent3_logs?: string[];
}

async function throwIfAuthError(res: Response, fallback403: string): Promise<void> {
  if (res.status === 403) {
    throw new PermissionError(await extractErrorDetail(res, fallback403));
  }
  if (res.status === 401) {
    throw new UnauthorizedError(await extractErrorDetail(res, "Session expired. Please sign in again."));
  }
}

export async function fetchProjects(): Promise<ProjectItem[]> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects`);
    await throwIfAuthError(res, "You do not have permission to view projects.");
    if (!res.ok) return [];
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return [];
  }
}

export async function deleteProject(projectId: string): Promise<boolean> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}`, {
    method: "DELETE",
  });
  await throwIfAuthError(res, "You do not have permission to delete this project.");
  return res.ok;
}

export async function fetchProjectArtifacts(projectId: string): Promise<ArtifactItem[]> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/workflow/${projectId}/artifacts`);
    await throwIfAuthError(res, "You do not have permission to view project artifacts.");
    if (!res.ok) return [];
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return [];
  }
}

export async function fetchProjectBranches(projectId: string): Promise<{ branches: string[]; current_branch: string | null }> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/branches`);
    await throwIfAuthError(res, "You do not have permission to view project branches.");
    if (!res.ok) return { branches: [], current_branch: null };
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return { branches: [], current_branch: null };
  }
}

export async function fetchProjectDiff(projectId: string): Promise<string> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/diff`);
    await throwIfAuthError(res, "You do not have permission to view project diff.");
    if (!res.ok) return "";
    const data = await res.json();
    return data.diff || "";
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return "";
  }
}

export async function fetchProjectFileContent(projectId: string, filePath: string): Promise<string> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/file?path=${encodeURIComponent(filePath)}`);
    await throwIfAuthError(res, "You do not have permission to read project files.");
    if (!res.ok) return "";
    const data = await res.json();
    return data.content || "";
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return "";
  }
}

export async function fetchProjectMessages(projectId: string): Promise<{ run_id: string | null; run_status?: string | null; messages: ChatMessage[] }> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/messages`);
    await throwIfAuthError(res, "You do not have permission to view project messages.");
    if (!res.ok) return { run_id: null, run_status: null, messages: [] };
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return { run_id: null, run_status: null, messages: [] };
  }
}

export function getProjectDownloadUrl(projectId: string): string {
  return `${API_BASE}/api/v1/projects/${projectId}/download`;
}

export async function downloadProjectArchive(projectId: string, projectName?: string): Promise<void> {
  const res = await authFetch(getProjectDownloadUrl(projectId));
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to download project archive.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(detail);
  }
  const blob = await res.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const safeName = (projectName || projectId).replace(/[^A-Za-z0-9._-]+/g, "_");
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = `${safeName}.zip`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

export interface AgentConfigItem {
  agent_type: string;
  agent_name: string;
  is_mandatory: boolean;
  is_enabled: boolean;
  provider: string;
  model_name: string;
}

export interface ProjectAgentsResponse {
  project_id: string;
  agents: AgentConfigItem[];
  toggles: {
    agent1: boolean;
    agent2: boolean;
    agent3: boolean;
    agent4: boolean;
    agent5: boolean;
  };
}

export async function createProject(
  name: string,
  description?: string,
  target_framework?: string,
  custom_workspace_path?: string,
  agent_toggles?: { agent1?: boolean; agent2?: boolean; agent3?: boolean; agent4?: boolean; agent5?: boolean }
): Promise<ProjectItem> {
  let res: Response;
  try {
    res = await authFetch(`${API_BASE}/api/v1/projects`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        description,
        target_framework: target_framework || "UNSPECIFIED",
        custom_workspace_path: custom_workspace_path || undefined,
        agent_toggles: agent_toggles || undefined,
      }),
    });
  } catch {
    throw new Error(
      `Cannot connect to AAISE backend at ${API_BASE}. Please ensure FastAPI is running (python run_backend.py).`
    );
  }

  if (!res.ok) {
    const msg = await extractErrorDetail(res, "Failed to create project");
    if (res.status === 403) throw new PermissionError(msg);
    if (res.status === 401) throw new UnauthorizedError(msg);
    throw new Error(msg);
  }
  return res.json();
}

export async function fetchProjectAgents(projectId: string): Promise<ProjectAgentsResponse | null> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/agents`);
    await throwIfAuthError(res, "You do not have permission to view project agents.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}

export async function updateProjectAgents(
  projectId: string,
  toggles: { agent1?: boolean; agent2?: boolean; agent3?: boolean; agent4?: boolean; agent5?: boolean }
): Promise<ProjectAgentsResponse | null> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/agents`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      agent1_enabled: toggles.agent1,
      agent2_enabled: toggles.agent2,
      agent3_enabled: toggles.agent3,
      agent4_enabled: toggles.agent4,
      agent5_enabled: toggles.agent5,
      toggles,
    }),
  });
  if (res.status === 403) {
    throw new PermissionError(await extractErrorDetail(res, "You do not have permission to configure agents."));
  }
  if (res.status === 401) {
    throw new UnauthorizedError("Session expired. Please sign in again.");
  }
  if (!res.ok) return null;
  return res.json();
}

export async function startWorkflow(
  req: WorkflowStartRequest,
  files?: File[]
): Promise<WorkflowStartResponse> {
  try {
    if (files && files.length > 0) {
      const formData = new FormData();
      if (req.project_id) formData.append("project_id", req.project_id);
      if (req.project_name) formData.append("project_name", req.project_name);
      if (req.target_agent) formData.append("target_agent", req.target_agent);
      formData.append("user_requirement", req.user_requirement);
      files.forEach((file) => formData.append("files", file));

      const res = await authFetch(`${API_BASE}/api/v1/workflow/start-multipart`, {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        const detail = await extractErrorDetail(res, `Failed to send message: ${res.status}`);
        if (res.status === 403) throw new PermissionError(detail);
        if (res.status === 401) throw new UnauthorizedError(detail);
        throw new Error(`Failed to send message: ${res.status} ${detail}`);
      }
      return res.json();
    }

    const res = await authFetch(`${API_BASE}/api/v1/workflow/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    });
    if (!res.ok) {
      const detail = await extractErrorDetail(res, `Failed to send message: ${res.status}`);
      if (res.status === 403) throw new PermissionError(detail);
      if (res.status === 401) throw new UnauthorizedError(detail);
      throw new Error(`Failed to send message: ${res.status} ${detail}`);
    }
    return res.json();
  } catch (err: unknown) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) {
      throw err;
    }
    if (err instanceof Error && err.message.includes("Failed to send message")) {
      throw err;
    }
    throw new Error(`Cannot connect to AAISE backend at ${API_BASE}. Please ensure FastAPI is running (python run_backend.py).`);
  }
}

export async function resolveApproval(req: ResolveApprovalRequest): Promise<ResolveApprovalResponse> {
  let res: Response;
  try {
    res = await authFetch(`${API_BASE}/api/v1/workflow/approval/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    });
  } catch {
    throw new Error(
      `Cannot connect to AAISE backend at ${API_BASE}. Please ensure FastAPI is running (python run_backend.py).`
    );
  }
  if (!res.ok) {
    const detail = await extractErrorDetail(res, `Failed to resolve approval: ${res.status}`);
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(`Failed to resolve approval: ${res.status} ${detail}`);
  }
  return res.json();
}

export async function cancelWorkflow(runIdOrProjectId: { runId?: string; projectId?: string }): Promise<{ status: string; [key: string]: unknown }> {
  const url = runIdOrProjectId.runId
    ? `${API_BASE}/api/v1/workflow/${runIdOrProjectId.runId}/cancel`
    : `${API_BASE}/api/v1/workflow/cancel?project_id=${runIdOrProjectId.projectId}`;
  let res: Response;
  try {
    res = await authFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  } catch {
    throw new Error(
      `Cannot connect to AAISE backend at ${API_BASE || "same-origin"}. Cancellation was NOT confirmed.`
    );
  }
  if (!res.ok) {
    const detail = await extractErrorDetail(res, res.statusText);
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(`Failed to cancel workflow (${res.status}): ${detail}`);
  }
  return res.json();
}

export interface WorkflowStreamHandle {
  close: () => void;
}

export function subscribeToWorkflowStream(
  runId: string,
  onEvent: (event: Record<string, unknown>) => void,
  onError?: (err: Event | Error) => void
): WorkflowStreamHandle {
  let closed = false;
  let es: EventSource | null = null;

  const openStream = (url: string) => {
    if (closed) return;
    es = new EventSource(url);
    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        onEvent(data);
      } catch (e) {
        console.error("Failed to parse SSE payload", e, event.data);
      }
    };
    es.onerror = (err) => {
      if (onError) onError(err);
    };
  };

  if (getAuthToken()) {
    void issueSseTicket(runId)
      .then((ticket) => {
        if (closed) return;
        const url = `${API_BASE}/api/v1/workflow/${runId}/stream?ticket=${encodeURIComponent(ticket)}`;
        openStream(url);
      })
      .catch((err) => {
        if (!closed && onError) {
          onError(err instanceof Error ? err : new Error(String(err)));
        }
      });
  } else {
    openStream(`${API_BASE}/api/v1/workflow/${runId}/stream`);
  }

  return {
    close: () => {
      closed = true;
      if (es) {
        es.close();
        es = null;
      }
    },
  };
}

export interface ProcessStatusResponse {
  project_id?: string;
  subsystem?: string;
  status: "RUNNING" | "STOPPED" | "ALREADY_RUNNING";
  pid?: number;
  port?: number;
  url?: string;
  started_at?: string;
  message?: string;
  info?: {
    project_id: string;
    subsystem: string;
    pid: number;
    port: number;
    url: string;
    status: string;
    started_at: string;
    log_count: number;
  };
  channel_app?: ProcessStatusResponse | null;
  mock_vendor_api?: ProcessStatusResponse | null;
  frontend?: ProcessStatusResponse | null;
}

export async function runProject(
  projectId: string,
  subsystem: string = "all"
): Promise<ProcessStatusResponse> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ subsystem }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to start project.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(`Failed to start project: ${detail}`);
  }
  return res.json();
}

export async function stopProject(
  projectId: string,
  subsystem?: string
): Promise<{ status: string; message: string }> {
  const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/stop`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ subsystem }),
  });
  if (!res.ok) {
    const detail = await extractErrorDetail(res, "Failed to stop project.");
    if (res.status === 403) throw new PermissionError(detail);
    if (res.status === 401) throw new UnauthorizedError(detail);
    throw new Error(`Failed to stop project: ${detail}`);
  }
  return res.json();
}

export async function fetchProjectStatus(
  projectId: string,
  subsystem: string = "all"
): Promise<ProcessStatusResponse> {
  try {
    const res = await authFetch(`${API_BASE}/api/v1/projects/${projectId}/status?subsystem=${subsystem}`);
    await throwIfAuthError(res, "You do not have permission to view project runtime status.");
    if (!res.ok) return { status: "STOPPED" };
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return { status: "STOPPED" };
  }
}

export interface AnalyticsOverview {
  total_projects: number;
  total_runs: number;
  tokens: {
    total: number;
    prompt: number;
    completion: number;
    cost_usd: number;
    invocations: number;
    avg_latency_ms: number;
    avg_latency_sec: number;
  };
  projects_summary?: Array<{
    id: string;
    name: string;
    target_framework: string;
    tokens: number;
    invocations: number;
  }>;
  qa: {
    total_runs: number;
    passed_runs: number;
    failed_runs: number;
    total_tests: number;
    passed_tests: number;
    failed_tests: number;
    pass_rate_pct: number;
  };
  security: {
    total_scans: number;
    passed_scans: number;
    total_findings: number;
    critical: number;
    high: number;
    medium: number;
    low: number;
  };
  approvals: {
    total: number;
    pending: number;
    approved: number;
    rejected: number;
  };
  guardrails?: {
    blocked_events: number;
    by_category?: Record<string, number>;
    events?: Array<{
      id: string;
      project_id: string;
      project_name: string;
      category: string;
      layer: string;
      reason: string;
      created_at: string | null;
    }>;
  };
  drift?: {
    token_used: number;
    token_limit: number;
    token_drift_pct: number;
    cost_used_usd: number;
    cost_limit_usd: number;
    cost_drift_pct: number;
    qa_pass_rate_pct: number;
    qa_baseline_pct: number;
    qa_drift_delta_pct: number;
    qa_status: "NOMINAL" | "DRIFT" | "NO_DATA";
    security_critical_high: number;
    security_status: "CLEAN" | "AT_RISK";
  };
  alerts?: Array<{
    severity: string;
    category: string;
    message: string;
  }>;
}

export interface AnalyticsInvocationItem {
  id: string;
  provider: string;
  model_name: string;
  latency_ms: number;
  latency_sec: number;
  llm_latency_sec?: number;
  task_duration_sec?: number | null;
  task_duration_label?: string | null;
  success: boolean;
  error_message?: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_usd: number;
  invoked_at: string | null;
  agent_name: string;
  task_type?: string;
  project_id?: string | null;
  project_name: string;
}

export interface AnalyticsTokensResponse {
  totals: {
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cost_usd: number;
    calls: number;
  };
  by_provider: Array<{
    provider: string;
    tokens: number;
    cost_usd: number;
    calls: number;
    avg_latency_ms: number;
  }>;
  by_model: Array<{
    model: string;
    provider: string;
    tokens: number;
    cost_usd: number;
    calls: number;
  }>;
  by_agent: Array<{
    agent_name: string;
    tokens: number;
    cost_usd: number;
    calls: number;
  }>;
  invocations: AnalyticsInvocationItem[];
}

export interface AnalyticsQAResultItem {
  id: string;
  test_key: string;
  category: string;
  endpoint: string;
  http_method: string;
  expected_status: number;
  actual_status_code: number;
  status: string;
  response_body?: string | null;
}

export interface AnalyticsQARunItem {
  id: string;
  project_id: string;
  project_name: string;
  execution_type: string;
  passed_count: number;
  failed_count: number;
  total_count: number;
  status: string;
  executed_at: string | null;
  results: AnalyticsQAResultItem[];
}

export interface AnalyticsQAReportsResponse {
  test_runs: AnalyticsQARunItem[];
}

export interface AnalyticsSecurityFindingItem {
  id: string;
  severity: string;
  vulnerability_type: string;
  target_repo: string;
  file_path: string;
  line_number?: number | null;
  description: string;
  remediation_advice: string;
  status: string;
  discovered_at: string | null;
}

export interface AnalyticsSecurityScanItem {
  id: string;
  project_id: string;
  project_name: string;
  scanner_type: string;
  status: string;
  scanned_at: string | null;
  findings_count: number;
  findings: AnalyticsSecurityFindingItem[];
}

export interface AnalyticsSecurityResponse {
  scans: AnalyticsSecurityScanItem[];
}

export interface AnalyticsApprovalItem {
  id: string;
  workflow_run_id: string;
  project_id?: string | null;
  project_name: string;
  gate_type: string;
  status: string;
  prompt_text: string;
  reviewer_comments?: string | null;
  requested_at: string | null;
  resolved_at?: string | null;
}

export interface AnalyticsApprovalsResponse {
  approvals: AnalyticsApprovalItem[];
}

export async function fetchAnalyticsOverview(projectId?: string): Promise<AnalyticsOverview | null> {
  try {
    const url = projectId
      ? `${API_BASE}/api/v1/analytics/overview?project_id=${projectId}`
      : `${API_BASE}/api/v1/analytics/overview`;
    const res = await authFetch(url);
    await throwIfAuthError(res, "You do not have permission to view analytics overview.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}

export async function fetchAnalyticsTokens(projectId?: string): Promise<AnalyticsTokensResponse | null> {
  try {
    const url = projectId
      ? `${API_BASE}/api/v1/analytics/tokens?project_id=${projectId}`
      : `${API_BASE}/api/v1/analytics/tokens`;
    const res = await authFetch(url);
    await throwIfAuthError(res, "You do not have permission to view token analytics.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}

export async function fetchAnalyticsQAReports(projectId?: string): Promise<AnalyticsQAReportsResponse | null> {
  try {
    const url = projectId
      ? `${API_BASE}/api/v1/analytics/qa-reports?project_id=${projectId}`
      : `${API_BASE}/api/v1/analytics/qa-reports`;
    const res = await authFetch(url);
    await throwIfAuthError(res, "You do not have permission to view QA analytics.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}

export async function fetchAnalyticsSecurity(projectId?: string): Promise<AnalyticsSecurityResponse | null> {
  try {
    const url = projectId
      ? `${API_BASE}/api/v1/analytics/security?project_id=${projectId}`
      : `${API_BASE}/api/v1/analytics/security`;
    const res = await authFetch(url);
    await throwIfAuthError(res, "You do not have permission to view security analytics.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}

export async function fetchAnalyticsApprovals(projectId?: string): Promise<AnalyticsApprovalsResponse | null> {
  try {
    const url = projectId
      ? `${API_BASE}/api/v1/analytics/approvals?project_id=${projectId}`
      : `${API_BASE}/api/v1/analytics/approvals`;
    const res = await authFetch(url);
    await throwIfAuthError(res, "You do not have permission to view approval analytics.");
    if (!res.ok) return null;
    return res.json();
  } catch (err) {
    if (err instanceof PermissionError || err instanceof UnauthorizedError) throw err;
    return null;
  }
}
