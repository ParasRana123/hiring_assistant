import React, { useEffect, useState } from "react";
import { Activity, RefreshCw } from "lucide-react";
import {
  api,
  DashboardSummary,
  HealthStatus,
  Opportunity,
  OpportunityFilters,
  SourceStatus,
} from "../api/client";
import { FilterBar } from "../components/FilterBar";
import { OpportunityCard } from "../components/OpportunityCard";
import { StatCard } from "../components/StatCard";

export const DashboardPage: React.FC = () => {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [sources, setSources] = useState<SourceStatus[]>([]);
  const [opportunities, setOpportunities] = useState<Opportunity[]>([]);
  const [filters, setFilters] = useState<OpportunityFilters>({});
  const [runningSource, setRunningSource] = useState<string | null>(null);

  const loadAll = async () => {
    const [sum, h, src, opps] = await Promise.all([
      api.getSummary(),
      api.getHealth(),
      api.getMonitoringStatus(),
      api.getOpportunities({ decision: "ACCEPT", ...filters }),
    ]);
    setSummary(sum);
    setHealth(h);
    setSources(src);
    setOpportunities(opps);
  };

  useEffect(() => {
    loadAll().catch(() => undefined);
  }, [filters]);

  const handleRun = async (src: "ats" | "careers" | "gmail" | "verify" | "global") => {
    setRunningSource(src);
    try {
      await api.runMonitor(src);
      await loadAll();
    } finally {
      setRunningSource(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <StatCard
          label="Total Eligible"
          value={summary?.total_eligible_opportunities ?? 0}
          subtitle="Internships + 0–1 YOE"
          accent="text-emerald-400"
        />
        <StatCard
          label="New Today"
          value={summary?.new_opportunities_today ?? 0}
          accent="text-indigo-400"
        />
        <StatCard
          label="Internships"
          value={summary?.internship_opportunities ?? 0}
          accent="text-cyan-400"
        />
        <StatCard
          label="Fresher Full-Time"
          value={summary?.fresher_fulltime_opportunities ?? 0}
          accent="text-violet-400"
        />
        <StatCard
          label="LinkedIn Posts"
          value={summary?.linkedin_announcements_count ?? 0}
          accent="text-sky-400"
        />
        <StatCard
          label="Companies Hiring"
          value={summary?.companies_currently_hiring ?? 0}
        />
        <StatCard
          label="Approaching Deadlines"
          value={summary?.approaching_deadlines_count ?? 0}
          accent="text-amber-400"
        />
        <StatCard
          label="Needs Review"
          value={summary?.needs_review_count ?? 0}
          subtitle="Ambiguous roles"
          accent="text-amber-300"
        />
      </div>

      {/* System & Monitoring Health */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-emerald-400" />
            <h2 className="text-base font-semibold text-white">Monitoring System Status</h2>
          </div>
          <div className="flex flex-wrap gap-2">
            {(["gmail", "ats", "careers", "global", "verify"] as const).map((src) => (
              <button
                key={src}
                type="button"
                disabled={runningSource !== null}
                onClick={() => handleRun(src)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-indigo-500 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${runningSource === src ? "animate-spin" : ""}`} />
                Run {src.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-3 text-xs">
          <span
            className={`rounded-full border px-3 py-1 ${
              health?.database_connected
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-rose-500/30 bg-rose-500/10 text-rose-300"
            }`}
          >
            Database: {health?.database_connected ? "Connected" : "Offline"}
          </span>
          <span
            className={`rounded-full border px-3 py-1 ${
              health?.redis_connected
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-amber-500/30 bg-amber-500/10 text-amber-300"
            }`}
          >
            Redis: {health?.redis_connected ? "Connected" : "In-Memory Fallback"}
          </span>
          <span
            className={`rounded-full border px-3 py-1 ${
              health?.ollama_reachable
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                : "border-amber-500/30 bg-amber-500/10 text-amber-300"
            }`}
          >
            Ollama Local LLM: {health?.ollama_reachable ? "Online" : "Rule Fallback Active"}
          </span>
        </div>

        {sources.length > 0 && (
          <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {sources.map((s) => (
              <div
                key={s.source_name}
                className="rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-2 text-xs"
              >
                <div className="flex items-center justify-between font-medium text-slate-200">
                  <span>{s.source_name}</span>
                  <span className={s.consecutive_failures > 0 ? "text-rose-400" : "text-emerald-400"}>
                    {s.consecutive_failures > 0 ? `${s.consecutive_failures} fail` : "Healthy"}
                  </span>
                </div>
                <div className="mt-1 text-slate-500">
                  Latency: {s.last_latency_ms ?? "—"} ms | Last Poll:{" "}
                  {s.last_successful_poll_at
                    ? new Date(s.last_successful_poll_at).toLocaleTimeString()
                    : "Never"}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <FilterBar filters={filters} onChange={setFilters} showCategoryFilter />

      <div className="space-y-4">
        <h2 className="text-base font-semibold text-white">
          Latest Eligible Opportunities ({opportunities.length})
        </h2>
        {opportunities.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            No eligible opportunities match the current filters yet. Connect Gmail OAuth or submit a LinkedIn post or seed the Watchlist ATS monitors to begin!
          </div>
        ) : (
          opportunities.map((opp) => (
            <OpportunityCard
              key={opp.id}
              opp={opp}
              onToggleSave={async (id) => {
                await api.toggleSave(id);
                await loadAll();
              }}
              onVerify={async (id) => {
                await api.verifyOpportunity(id);
                await loadAll();
              }}
            />
          ))
        )}
      </div>
    </div>
  );
};
