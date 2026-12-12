import React, { useState } from "react";
import {
  AlertCircle,
  Briefcase,
  Building2,
  GraduationCap,
  LayoutDashboard,
  Linkedin,
  Radar,
  Settings,
} from "lucide-react";
import { DashboardPage } from "./pages/DashboardPage";
import { LinkedInPage } from "./pages/LinkedInPage";
import { OpportunityFeedPage } from "./pages/OpportunityFeedPage";
import { SettingsPage } from "./pages/SettingsPage";
import { WatchlistPage } from "./pages/WatchlistPage";

type TabId =
  | "dashboard"
  | "linkedin"
  | "internships"
  | "fresher"
  | "review"
  | "watchlist"
  | "settings";

const TABS: { id: TabId; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "linkedin", label: "LinkedIn", icon: Linkedin },
  { id: "internships", label: "Internships", icon: GraduationCap },
  { id: "fresher", label: "Fresher Full-Time", icon: Briefcase },
  { id: "review", label: "Needs Review", icon: AlertCircle },
  { id: "watchlist", label: "Watchlist", icon: Building2 },
  { id: "settings", label: "Settings", icon: Settings },
];

export function App() {
  const [activeTab, setActiveTab] = useState<TabId>("dashboard");

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600/20 border border-indigo-500/40 text-indigo-400">
              <Radar className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">Hiring Radar</h1>
              <p className="text-[11px] text-slate-400">
                Early-Warning Intelligence • Software Internships &amp; 0–1 YOE Fresher Roles
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap gap-1">
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const isActive = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    isActive
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {activeTab === "dashboard" && <DashboardPage />}
        {activeTab === "linkedin" && <LinkedInPage />}
        {activeTab === "internships" && (
          <OpportunityFeedPage
            title="Eligible Software & Tech Internships"
            subtitle="All verified software/technology internships (accepted regardless of prior experience wording)."
            fixedDecision="ACCEPT"
            fixedCategory="INTERNSHIP"
          />
        )}
        {activeTab === "fresher" && (
          <OpportunityFeedPage
            title="Fresher & Graduate Full-Time Roles (0–1 YOE)"
            subtitle="Strictly filtered full-time software roles requiring 0–1 years of professional experience."
            fixedDecision="ACCEPT"
            fixedCategory="FRESHER_FULLTIME"
          />
        )}
        {activeTab === "review" && (
          <OpportunityFeedPage
            title="Needs Review Queue"
            subtitle="Ambiguous full-time roles missing explicit experience or graduate criteria. Instant alerts are withheld until approved."
            fixedDecision="NEEDS_REVIEW"
          />
        )}
        {activeTab === "watchlist" && <WatchlistPage />}
        {activeTab === "settings" && <SettingsPage />}
      </main>
    </div>
  );
}

export default App;
