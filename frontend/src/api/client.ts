export interface OpportunitySource {
  id: number;
  source_type: string;
  external_job_id: string | null;
  source_url: string | null;
  first_seen_at: string;
  last_seen_at: string;
}

export interface Opportunity {
  id: number;
  company_name: string;
  title: string;
  category: "INTERNSHIP" | "FRESHER_FULLTIME" | "EXCLUDED" | "UNKNOWN";
  eligibility_decision: "ACCEPT" | "REJECT" | "NEEDS_REVIEW";
  eligibility_reason: string | null;
  relevance_score: number;
  experience_min_years: number | null;
  experience_max_years: number | null;
  experience_text: string | null;
  graduation_batches: string[];
  required_skills: string[];
  location: string | null;
  work_mode: string;
  description: string | null;
  primary_source: string;
  application_url: string | null;
  original_linkedin_post_url: string | null;
  verification_status: string;
  verification_http_status: number | null;
  verification_note: string | null;
  is_active: boolean;
  is_saved: boolean;
  published_at: string | null;
  first_detected_at: string;
  last_seen_at: string;
  application_deadline: string | null;
  last_verified_at: string | null;
  notification_sent_at: string | null;
  sources: OpportunitySource[];
}

export interface LinkedInPostItem {
  id: number;
  opportunity_id: number | null;
  post_url: string | null;
  application_url: string | null;
  post_content: string;
  ingestion_channel: string;
  detected_at: string;
  recruiter_name: string | null;
  recruiter_designation: string | null;
  company_name: string | null;
  job_title: string | null;
  category: string | null;
  eligibility_decision: string | null;
  eligibility_reason: string | null;
  relevance_score: number | null;
}

export interface DashboardSummary {
  total_eligible_opportunities: number;
  new_opportunities_today: number;
  internship_opportunities: number;
  fresher_fulltime_opportunities: number;
  needs_review_count: number;
  linkedin_announcements_count: number;
  companies_currently_hiring: number;
  approaching_deadlines_count: number;
  monitoring_active_sources: number;
  monitoring_failing_sources: number;
}

export interface WatchlistItem {
  id: number;
  company_id: number;
  company_name: string;
  company_slug: string;
  industry_group: string | null;
  priority: number;
  is_active: boolean;
  career_page_url: string | null;
  ats_provider: string | null;
  ats_board_token: string | null;
  notes: string | null;
  open_opportunities_count: number;
  last_checked_at: string | null;
  created_at: string;
}

export interface SettingsData {
  telegram_configured: boolean;
  telegram_chat_id: string | null;
  telegram_enabled: boolean;
  gmail_connected: boolean;
  gmail_account_email: string | null;
  email_notifications_enabled: boolean;
  notification_email_to: string | null;
  preferred_locations: string[];
  preferred_batches: string[];
  preferred_technologies: string[];
  ats_poll_interval_seconds: number;
  career_poll_interval_seconds: number;
  gmail_poll_interval_seconds: number;
}

export interface SourceStatus {
  source_name: string;
  source_type: string;
  is_enabled: boolean;
  poll_interval_seconds: number;
  last_successful_poll_at: string | null;
  last_detected_opportunity_at: string | null;
  consecutive_failures: number;
  total_failures: number;
  last_error: string | null;
  last_latency_ms: number | null;
}

export interface HealthStatus {
  status: string;
  app_name: string;
  environment: string;
  database_connected: boolean;
  redis_connected: boolean;
  ollama_reachable: boolean;
  timestamp: string;
}

export interface OpportunityFilters {
  decision?: string;
  category?: string;
  company?: string;
  title?: string;
  location?: string;
  graduation_year?: string;
  technology?: string;
  source?: string;
  work_mode?: string;
  detected_after?: string;
  saved_only?: boolean;
}

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  getHealth: () => apiFetch<HealthStatus>("/health"),
  getSummary: () => apiFetch<DashboardSummary>("/api/v1/dashboard/summary"),
  getOpportunities: (filters: OpportunityFilters = {}) => {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") {
        params.set(k, String(v));
      }
    });
    const qs = params.toString();
    return apiFetch<Opportunity[]>(`/api/v1/opportunities${qs ? `?${qs}` : ""}`);
  },
  updateDecision: (id: number, decision: "ACCEPT" | "REJECT" | "NEEDS_REVIEW") =>
    apiFetch<Opportunity>(`/api/v1/opportunities/${id}/decision?decision=${decision}`, { method: "PATCH" }),
  toggleSave: (id: number) => apiFetch<Opportunity>(`/api/v1/opportunities/${id}/save`, { method: "POST" }),
  verifyOpportunity: (id: number) => apiFetch<Opportunity>(`/api/v1/opportunities/${id}/verify`, { method: "POST" }),

  getLinkedInPosts: (decision?: string) =>
    apiFetch<LinkedInPostItem[]>(`/api/v1/linkedin/posts${decision ? `?decision=${decision}` : ""}`),
  ingestLinkedInManual: (payload: {
    post_url?: string;
    application_url?: string;
    company_name?: string;
    recruiter_name?: string;
    recruiter_designation?: string;
    post_content: string;
  }) =>
    apiFetch<Opportunity>("/api/v1/linkedin/ingest/url", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  syncGmailLinkedIn: () => apiFetch<{ emails_scanned: number; opportunities_processed: number }>("/api/v1/linkedin/sync-gmail", { method: "POST" }),
  getGmailAuthUrl: () => apiFetch<{ auth_url: string; state: string }>("/api/v1/auth/gmail/url"),
  disconnectGmail: () => apiFetch<{ disconnected: boolean }>("/api/v1/auth/gmail/disconnect", { method: "POST" }),

  getWatchlist: (search?: string, industry?: string) => {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (industry) params.set("industry", industry);
    const qs = params.toString();
    return apiFetch<WatchlistItem[]>(`/api/v1/watchlist${qs ? `?${qs}` : ""}`);
  },
  seedWatchlist: () => apiFetch<WatchlistItem[]>("/api/v1/watchlist/seed", { method: "POST" }),
  addWatchlist: (payload: {
    company_name: string;
    industry_group?: string;
    priority: number;
    ats_provider?: string;
    ats_board_token?: string;
    career_page_url?: string;
    notes?: string;
  }) => apiFetch<WatchlistItem>("/api/v1/watchlist", { method: "POST", body: JSON.stringify(payload) }),
  updateWatchlist: (id: number, payload: Partial<WatchlistItem>) =>
    apiFetch<WatchlistItem>(`/api/v1/watchlist/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  probeAts: (id: number) => apiFetch<WatchlistItem>(`/api/v1/watchlist/${id}/probe-ats`, { method: "POST" }),
  enrichContacts: (maxCompanies = 250) =>
    apiFetch<Record<string, unknown>>(`/api/v1/watchlist/enrich-contacts?max_companies=${maxCompanies}`, {
      method: "POST",
    }),
  deleteWatchlist: (id: number) => apiFetch<{ deleted: boolean }>(`/api/v1/watchlist/${id}`, { method: "DELETE" }),

  getSettings: () => apiFetch<SettingsData>("/api/v1/settings"),
  updateSettings: (payload: Record<string, unknown>) =>
    apiFetch<SettingsData>("/api/v1/settings", { method: "PUT", body: JSON.stringify(payload) }),
  testTelegram: () => apiFetch<{ ok: boolean }>("/api/v1/settings/test-telegram", { method: "POST" }),

  getMonitoringStatus: () => apiFetch<SourceStatus[]>("/api/v1/monitoring/status"),
  runMonitor: (source: "ats" | "careers" | "gmail" | "verify" | "global") =>
    apiFetch<Record<string, number>>(`/api/v1/monitoring/run/${source}`, { method: "POST" }),
};
