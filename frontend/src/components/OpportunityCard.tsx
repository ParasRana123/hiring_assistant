import React from "react";
import {
  Bookmark,
  CheckCircle2,
  ExternalLink,
  MapPin,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { Opportunity } from "../api/client";

interface OpportunityCardProps {
  opp: Opportunity;
  onToggleSave?: (id: number) => void;
  onVerify?: (id: number) => void;
  onDecision?: (id: number, decision: "ACCEPT" | "REJECT") => void;
}

export const OpportunityCard: React.FC<OpportunityCardProps> = ({
  opp,
  onToggleSave,
  onVerify,
  onDecision,
}) => {
  const isInternship = opp.category === "INTERNSHIP";
  const decisionBadge =
    opp.eligibility_decision === "ACCEPT"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
      : opp.eligibility_decision === "NEEDS_REVIEW"
        ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
        : "bg-rose-500/15 text-rose-300 border-rose-500/30";

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 transition hover:border-slate-700">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
              {opp.company_name}
            </span>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                isInternship
                  ? "border-cyan-500/30 bg-cyan-500/15 text-cyan-300"
                  : "border-violet-500/30 bg-violet-500/15 text-violet-300"
              }`}
            >
              {isInternship ? "Internship" : "Fresher Full-Time (0–1 YOE)"}
            </span>
            <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${decisionBadge}`}>
              {opp.eligibility_decision}
            </span>
          </div>
          <h3 className="mt-1.5 text-lg font-semibold text-white">{opp.title}</h3>
        </div>

        <div className="flex items-center gap-2">
          <div className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1 text-right">
            <div className="text-[10px] uppercase tracking-wider text-slate-400">Priority</div>
            <div className="text-sm font-bold text-indigo-300">{opp.relevance_score}/100</div>
          </div>
          {onToggleSave && (
            <button
              type="button"
              onClick={() => onToggleSave(opp.id)}
              title={opp.is_saved ? "Unsave" : "Save"}
              className={`rounded-lg border p-2 transition ${
                opp.is_saved
                  ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                  : "border-slate-700 bg-slate-950 text-slate-400 hover:text-white"
              }`}
            >
              <Bookmark className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-slate-300">
        <span className="flex items-center gap-1">
          <MapPin className="h-3.5 w-3.5 text-slate-400" />
          {opp.location || "Location Unspecified"} ({opp.work_mode})
        </span>
        <span>Experience: {opp.experience_text || (isInternship ? "Internship" : "0–1 years")}</span>
        <span>
          Batch:{" "}
          {opp.graduation_batches.length > 0 ? opp.graduation_batches.join(", ") : "Any / Unknown"}
        </span>
        <span>Source: {opp.primary_source}</span>
        <span>Detected: {new Date(opp.first_detected_at).toLocaleString()}</span>
      </div>

      {opp.required_skills.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {opp.required_skills.slice(0, 8).map((skill) => (
            <span
              key={skill}
              className="rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 text-xs text-slate-300"
            >
              {skill}
            </span>
          ))}
        </div>
      )}

      {opp.eligibility_reason && (
        <p className="mt-3 text-xs text-slate-400">{opp.eligibility_reason}</p>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          {opp.application_url && (
            <a
              href={opp.application_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
            >
              Apply Now <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
          {opp.original_linkedin_post_url && (
            <a
              href={opp.original_linkedin_post_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/20"
            >
              LinkedIn Post <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
          {onVerify && (
            <button
              type="button"
              onClick={() => onVerify(opp.id)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:border-slate-500"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {opp.verification_status === "VERIFIED_ACTIVE"
                ? "Verified Active"
                : opp.verification_status}
            </button>
          )}
        </div>

        {onDecision && opp.eligibility_decision === "NEEDS_REVIEW" && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onDecision(opp.id, "ACCEPT")}
              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> Approve &amp; Alert
            </button>
            <button
              type="button"
              onClick={() => onDecision(opp.id, "REJECT")}
              className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
            >
              <XCircle className="h-3.5 w-3.5" /> Reject
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
