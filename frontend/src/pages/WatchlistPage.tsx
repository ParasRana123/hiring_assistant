import React, { useEffect, useState } from "react";
import { Building2, Download, Plus, Sparkles, Trash2 } from "lucide-react";
import { api, WatchlistItem } from "../api/client";

export const WatchlistPage: React.FC = () => {
  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [search, setSearch] = useState("");
  const [industry, setIndustry] = useState("");

  const [companyName, setCompanyName] = useState("");
  const [industryGroup, setIndustryGroup] = useState("");
  const [priority, setPriority] = useState(3);
  const [atsProvider, setAtsProvider] = useState("");
  const [atsToken, setAtsToken] = useState("");
  const [careerUrl, setCareerUrl] = useState("");
  const [enrichMsg, setEnrichMsg] = useState<string | null>(null);
  const [enriching, setEnriching] = useState(false);

  const load = async () => {
    const data = await api.getWatchlist(search || undefined, industry || undefined);
    setItems(data);
  };

  useEffect(() => {
    load().catch(() => undefined);
  }, [search, industry]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!companyName.trim()) return;
    await api.addWatchlist({
      company_name: companyName,
      industry_group: industryGroup || undefined,
      priority,
      ats_provider: atsProvider || undefined,
      ats_board_token: atsToken || undefined,
      career_page_url: careerUrl || undefined,
    });
    setCompanyName("");
    setIndustryGroup("");
    setAtsProvider("");
    setAtsToken("");
    setCareerUrl("");
    await load();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-white">Company Watchlist</h2>
          <p className="mt-1 text-sm text-slate-400">
            Prioritize product companies &amp; startups while still discovering companies outside your watchlist.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={enriching}
            onClick={async () => {
              setEnriching(true);
              setEnrichMsg(null);
              try {
                const res = await api.enrichContacts(300);
                setEnrichMsg(
                  `Scanned ${res.companies_scanned ?? 0} companies: added ${res.public_emails_added ?? 0} public emails (Apollo: ${res.apollo_status ?? "n/a"})`
                );
              } catch (err) {
                setEnrichMsg(err instanceof Error ? err.message : "Enrichment failed");
              } finally {
                setEnriching(false);
              }
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3.5 py-2 text-xs font-medium text-sky-300 hover:bg-sky-500/25 disabled:opacity-50"
          >
            {enriching ? "Scanning Contacts..." : "Enrich HR Contacts"}
          </button>
          <a
            href="/api/v1/watchlist/contacts.csv"
            download="company_hr_contacts.csv"
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3.5 py-2 text-xs font-medium text-emerald-300 hover:bg-emerald-500/25"
          >
            <Download className="h-4 w-4" /> Export HR Contacts CSV
          </a>
          <button
            type="button"
            onClick={async () => {
              await api.seedWatchlist();
              await load();
            }}
            className="inline-flex items-center gap-2 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25"
          >
            <Sparkles className="h-4 w-4" /> Seed Top Tech Companies
          </button>
        </div>
      </div>

      {enrichMsg && (
        <div className="rounded-lg border border-sky-500/40 bg-sky-500/10 px-4 py-2 text-xs text-sky-200">
          {enrichMsg}
        </div>
      )}

      <form
        onSubmit={handleAdd}
        className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-3"
      >
        <h3 className="text-sm font-semibold text-white">Add Company to Monitor</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <input
            type="text"
            required
            placeholder="Company name (e.g. Razorpay)"
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          />
          <input
            type="text"
            placeholder="Industry (e.g. Fintech, AI, SaaS)"
            value={industryGroup}
            onChange={(e) => setIndustryGroup(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          />
          <select
            value={atsProvider}
            onChange={(e) => setAtsProvider(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          >
            <option value="">No ATS / Career Page Only</option>
            <option value="greenhouse">Greenhouse ATS</option>
            <option value="lever">Lever ATS</option>
            <option value="ashby">Ashby ATS</option>
            <option value="workday">Workday Careers</option>
            <option value="keka">Keka Hire</option>
          </select>
          <input
            type="text"
            placeholder="ATS Token or Workday/Keka URL"
            value={atsToken}
            onChange={(e) => setAtsToken(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          />
          <input
            type="url"
            placeholder="Public Career Page URL (optional)"
            value={careerUrl}
            onChange={(e) => setCareerUrl(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          />
          <div className="flex items-center gap-2">
            <label className="text-xs text-slate-400">Priority (1-10):</label>
            <input
              type="number"
              min={1}
              max={10}
              value={priority}
              onChange={(e) => setPriority(Number(e.target.value))}
              className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
            <button
              type="submit"
              className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
            >
              <Plus className="h-4 w-4" /> Add
            </button>
          </div>
        </div>
      </form>

      <div className="flex flex-wrap gap-3">
        <input
          type="text"
          placeholder="Search watchlist..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Filter by industry..."
          value={industry}
          onChange={(e) => setIndustry(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {items.map((item) => (
          <div
            key={item.id}
            className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 flex items-start justify-between gap-3"
          >
            <div>
              <div className="flex items-center gap-2">
                <Building2 className="h-4 w-4 text-indigo-400" />
                <h4 className="font-semibold text-white">{item.company_name}</h4>
                <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                  P{item.priority}
                </span>
                {item.industry_group && (
                  <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-300">
                    {item.industry_group}
                  </span>
                )}
              </div>
              <div className="mt-2 text-xs text-slate-400 space-y-1">
                <div>
                  Monitor:{" "}
                  {item.ats_provider
                    ? `${item.ats_provider.toUpperCase()} (${item.ats_board_token})`
                    : item.career_page_url || "LinkedIn / Discovery only"}
                </div>
                <div>Open Eligible Roles: {item.open_opportunities_count}</div>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {!item.ats_provider && (
                <button
                  type="button"
                  onClick={async () => {
                    await api.probeAts(item.id);
                    await load();
                  }}
                  className="rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-2.5 py-1 text-xs font-medium text-indigo-300 hover:bg-indigo-500/20"
                >
                  Auto-Detect ATS
                </button>
              )}
              <button
                type="button"
                onClick={async () => {
                  await api.updateWatchlist(item.id, { is_active: !item.is_active });
                  await load();
                }}
                className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                  item.is_active
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                    : "border-slate-700 bg-slate-950 text-slate-400"
                }`}
              >
                {item.is_active ? "Active" : "Paused"}
              </button>
              <button
                type="button"
                onClick={async () => {
                  await api.deleteWatchlist(item.id);
                  await load();
                }}
                className="rounded-lg border border-slate-700 p-1.5 text-slate-400 hover:border-rose-500/40 hover:text-rose-300"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
