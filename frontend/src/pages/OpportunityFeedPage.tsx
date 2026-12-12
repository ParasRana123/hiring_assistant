import React, { useEffect, useState } from "react";
import { api, Opportunity, OpportunityFilters } from "../api/client";
import { FilterBar } from "../components/FilterBar";
import { OpportunityCard } from "../components/OpportunityCard";

interface OpportunityFeedPageProps {
  title: string;
  subtitle: string;
  fixedDecision: "ACCEPT" | "NEEDS_REVIEW";
  fixedCategory?: "INTERNSHIP" | "FRESHER_FULLTIME";
}

export const OpportunityFeedPage: React.FC<OpportunityFeedPageProps> = ({
  title,
  subtitle,
  fixedDecision,
  fixedCategory,
}) => {
  const [opportunities, setOpportunities] = useState<Opportunity[]>([]);
  const [filters, setFilters] = useState<OpportunityFilters>({});

  const load = async () => {
    const data = await api.getOpportunities({
      decision: fixedDecision,
      category: fixedCategory,
      ...filters,
    });
    setOpportunities(data);
  };

  useEffect(() => {
    load().catch(() => undefined);
  }, [fixedDecision, fixedCategory, filters]);

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-xl font-bold text-white">{title}</h2>
        <p className="mt-1 text-sm text-slate-400">{subtitle}</p>
      </div>

      <FilterBar filters={filters} onChange={setFilters} />

      <div className="space-y-4">
        {opportunities.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            No opportunities found in this view.
          </div>
        ) : (
          opportunities.map((opp) => (
            <OpportunityCard
              key={opp.id}
              opp={opp}
              onToggleSave={async (id) => {
                await api.toggleSave(id);
                await load();
              }}
              onVerify={async (id) => {
                await api.verifyOpportunity(id);
                await load();
              }}
              onDecision={
                fixedDecision === "NEEDS_REVIEW"
                  ? async (id, dec) => {
                      await api.updateDecision(id, dec);
                      await load();
                    }
                  : undefined
              }
            />
          ))
        )}
      </div>
    </div>
  );
};
