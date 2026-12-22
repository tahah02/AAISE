import React from "react";
import { Zap, Activity } from "lucide-react";

interface QuickTelemetry {
  tokens: {
    total: number;
    prompt: number;
    completion: number;
    cost_usd: number;
    invocations: number;
    avg_latency_sec: number;
    avg_latency_ms: number;
  };
  qa: {
    pass_rate_pct: number;
    passed_tests: number;
    total_tests: number;
  };
  projects_summary?: Array<{ tokens: number; [key: string]: unknown }>;
}

interface TelemetryPanelProps {
  quickTelemetry: QuickTelemetry | null;
  setShowAnalyticsModal: (show: boolean) => void;
}

export const TelemetryPanel: React.FC<TelemetryPanelProps> = ({
  quickTelemetry,
  setShowAnalyticsModal,
}) => {
  return (
    <div className="space-y-4">
      <div className="p-3.5 rounded-xl bg-[#16181d] border border-white/[0.08] space-y-3">
        <div className="flex items-center justify-between border-b border-white/[0.07] pb-2">
          <span className="font-medium text-zinc-200 flex items-center gap-1.5 text-xs">
            <Zap className="h-3.5 w-3.5 text-amber-400" /> Live Telemetry
          </span>
          <span className="text-[10px] bg-white/[0.04] text-zinc-400 border border-white/[0.07] px-2 py-0.5 rounded-full font-mono">
            aaise.db
          </span>
        </div>

        {quickTelemetry ? (
          <div className="space-y-3 font-sans text-xs">
            {quickTelemetry.tokens.total === 0 && (
              <div className="p-2 rounded-md bg-white/[0.03] border border-white/[0.07] text-zinc-400 text-[11px] flex items-center justify-between">
                <span>0 tokens in this project</span>
                <span className="font-mono font-medium text-zinc-200">
                  Global:{" "}
                  {quickTelemetry.projects_summary
                    ? quickTelemetry.projects_summary
                        .reduce((acc, p) => acc + p.tokens, 0)
                        .toLocaleString()
                    : "0"}
                </span>
              </div>
            )}
            <div className="grid grid-cols-2 gap-2 font-mono">
              <div className="p-2.5 rounded-lg bg-[#0e0f13] border border-white/[0.06]">
                <div className="text-[10px] text-zinc-500 uppercase font-sans">Total Tokens</div>
                <div className="text-base font-semibold text-zinc-100 mt-0.5">
                  {quickTelemetry.tokens.total.toLocaleString()}
                </div>
                <div className="text-[9.5px] text-zinc-500 mt-0.5">
                  P: {quickTelemetry.tokens.prompt.toLocaleString()} | C:{" "}
                  {quickTelemetry.tokens.completion.toLocaleString()}
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0e0f13] border border-white/[0.06]">
                <div className="text-[10px] text-zinc-500 uppercase font-sans">Estimated Cost</div>
                <div className="text-base font-semibold text-emerald-400 mt-0.5">
                  ${quickTelemetry.tokens.cost_usd.toFixed(4)}
                </div>
                <div className="text-[9.5px] text-zinc-500 mt-0.5">
                  {quickTelemetry.tokens.invocations} calls logged
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0e0f13] border border-white/[0.06]">
                <div className="text-[10px] text-zinc-500 uppercase font-sans">Avg Latency</div>
                <div className="text-base font-semibold text-zinc-100 mt-0.5">
                  {quickTelemetry.tokens.avg_latency_sec}s
                </div>
                <div className="text-[9.5px] text-zinc-500 mt-0.5">
                  {quickTelemetry.tokens.avg_latency_ms} ms avg
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-[#0e0f13] border border-white/[0.06]">
                <div className="text-[10px] text-zinc-500 uppercase font-sans">QA Pass Rate</div>
                <div className="text-base font-semibold text-zinc-100 mt-0.5">
                  {quickTelemetry.qa.pass_rate_pct}%
                </div>
                <div className="text-[9.5px] text-zinc-500 mt-0.5">
                  {quickTelemetry.qa.passed_tests}/{quickTelemetry.qa.total_tests} tests
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setShowAnalyticsModal(true)}
              className="w-full mt-2 py-2 px-3 rounded-lg bg-white/[0.05] hover:bg-white/[0.09] border border-white/[0.09] text-zinc-200 text-xs font-medium flex items-center justify-center gap-2 transition cursor-pointer"
            >
              <Activity className="h-3.5 w-3.5" />
              Open Analytics &amp; Telemetry Portal
            </button>
          </div>
        ) : (
          <div className="text-zinc-500 text-xs py-4 text-center">
            Loading telemetry...
          </div>
        )}
      </div>
    </div>
  );
};
