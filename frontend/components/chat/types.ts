export interface NextAgentSuggestion {
  agentId: string;
  label: string;
  prompt?: string;
  reason?: string;
}

export interface ChatMessage {
  id: string;
  sender: "user" | "assistant" | "agent1" | "agent2" | "agent3" | "agent4" | "agent5";
  senderName: string;
  timestamp: string;
  text?: string;
  checklist?: string[];
  nextAgentSuggestions?: NextAgentSuggestion[];
  specsReady?: boolean;
  approvalRequired?: boolean;
  isApprovalCard?: boolean;
  approvalId?: string;
  gateType?: string;
  isApproved?: boolean;
  status?: string;
  is_release_completed?: boolean;
  has_mock_repo?: boolean;
  metadata?: {
    is_release_completed?: boolean;
    has_mock_repo?: boolean;
    [key: string]: unknown;
  };
  attachedFiles?: {
    name: string;
    size?: number;
    type?: string;
  }[];
  workingTasks?: string[];
  buildInfo?: {
    buildSuccess: boolean;
    wasRepaired?: boolean;
    attempts?: number;
    framework?: string;
    errorSummary?: string | null;
  };
  qaReport?: {
    status: string;
    passedCount: number;
    failedCount: number;
    totalCount: number;
    liveExecuted?: boolean;
    testResults: Array<{
      testKey: string;
      name: string;
      category?: string;
      httpMethod: string;
      endpoint: string;
      expectedStatus: number;
      actualStatus: number;
      latency: string;
      status: string;
      details: string;
      curlCommand?: string;
      requestPayload?: unknown;
      responseBody?: string;
    }>;
  };
  telemetry?: {
    totalTokens: number;
    promptTokens?: number;
    completionTokens?: number;
    latencyMs?: number;
    latencySec: number;
    llmLatencySec?: number;
    taskDurationSec?: number;
    taskDurationLabel?: string;
    durationLabel?: string;
    estimatedCostUsd?: number;
    costLabel: string;
    provider?: string;
    model: string;
    isFreeTier?: boolean;
    displayBadge?: string;
  };
}
