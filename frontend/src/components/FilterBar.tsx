import React from "react";
import { OpportunityFilters } from "../api/client";

interface FilterBarProps {
  filters: OpportunityFilters;
  onChange: (next: OpportunityFilters) => void;
  showCategoryFilter?: boolean;
}

export const FilterBar: React.FC<FilterBarProps> = ({
  filters,
  onChange,
  showCategoryFilter = false,
}) => {
  const update = (key: keyof OpportunityFilters, value: string | boolean) => {
    onChange({ ...filters, [key]: value });
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <input
          type="text"
          placeholder="Filter by company..."
          value={filters.company || ""}
          onChange={(e) => update("company", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Filter by job title..."
          value={filters.title || ""}
          onChange={(e) => update("title", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Location (e.g. Bengaluru, Remote)..."
          value={filters.location || ""}
          onChange={(e) => update("location", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <input
          type="text"
          placeholder="Technology (e.g. Python, React)..."
          value={filters.technology || ""}
          onChange={(e) => update("technology", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <select
          value={filters.graduation_year || ""}
          onChange={(e) => update("graduation_year", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Graduation Years</option>
          <option value="2025">2025 Batch</option>
          <option value="2026">2026 Batch</option>
          <option value="2027">2027 Batch</option>
          <option value="2028">2028 Batch</option>
        </select>
        <select
          value={filters.source || ""}
          onChange={(e) => update("source", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Sources</option>
          <option value="LINKEDIN_GMAIL">LinkedIn (Gmail)</option>
          <option value="LINKEDIN_MANUAL">LinkedIn (Manual)</option>
          <option value="LINKEDIN_IMPORT">LinkedIn (Import)</option>
          <option value="ATS_GREENHOUSE">Greenhouse ATS</option>
          <option value="ATS_LEVER">Lever ATS</option>
          <option value="ATS_ASHBY">Ashby ATS</option>
          <option value="ATS_WORKDAY">Workday Careers</option>
          <option value="ATS_KEKA">Keka Hire</option>
          <option value="CAREER_PAGE">Career Page</option>
          <option value="RSS_FEED">Startup / RSS</option>
        </select>
        <select
          value={filters.work_mode || ""}
          onChange={(e) => update("work_mode", e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Work Modes</option>
          <option value="REMOTE">Remote</option>
          <option value="HYBRID">Hybrid</option>
          <option value="ONSITE">On-site</option>
        </select>
        {showCategoryFilter ? (
          <select
            value={filters.category || ""}
            onChange={(e) => update("category", e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            <option value="">All Eligible Types</option>
            <option value="INTERNSHIP">Internship</option>
            <option value="FRESHER_FULLTIME">Fresher Full-Time (0–1 YOE)</option>
          </select>
        ) : (
          <input
            type="date"
            aria-label="Detected after date"
            value={filters.detected_after ? filters.detected_after.slice(0, 10) : ""}
            onChange={(e) =>
              update("detected_after", e.target.value ? `${e.target.value}T00:00:00Z` : "")
            }
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
          />
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={Boolean(filters.saved_only)}
            onChange={(e) => update("saved_only", e.target.checked)}
            className="rounded border-slate-600 bg-slate-950 text-indigo-500"
          />
          Saved opportunities only
        </label>
        <button
          type="button"
          onClick={() => onChange({})}
          className="text-xs font-medium text-slate-400 hover:text-slate-200"
        >
          Reset filters
        </button>
      </div>
    </div>
  );
};
