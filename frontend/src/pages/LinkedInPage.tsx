import React, { useEffect, useState } from "react";
import { ExternalLink, Mail, PlusCircle, UserCheck } from "lucide-react";
import { api, LinkedInPostItem } from "../api/client";

export const LinkedInPage: React.FC = () => {
  const [posts, setPosts] = useState<LinkedInPostItem[]>([]);
  const [postUrl, setPostUrl] = useState("");
  const [appUrl, setAppUrl] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [recruiterName, setRecruiterName] = useState("");
  const [recruiterDesig, setRecruiterDesig] = useState("");
  const [postContent, setPostContent] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadPosts = async () => {
    const data = await api.getLinkedInPosts();
    setPosts(data);
  };

  useEffect(() => {
    loadPosts().catch(() => undefined);
  }, []);

  const handleIngest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!postContent.trim()) return;
    setSubmitting(true);
    setStatusMsg(null);
    try {
      const opp = await api.ingestLinkedInManual({
        post_url: postUrl || undefined,
        application_url: appUrl || undefined,
        company_name: companyName || undefined,
        recruiter_name: recruiterName || undefined,
        recruiter_designation: recruiterDesig || undefined,
        post_content: postContent,
      });
      setStatusMsg(`Classified as ${opp.eligibility_decision} (${opp.category}) — Score ${opp.relevance_score}/100`);
      setPostUrl("");
      setAppUrl("");
      setCompanyName("");
      setRecruiterName("");
      setRecruiterDesig("");
      setPostContent("");
      await loadPosts();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to ingest LinkedIn post");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSyncGmail = async () => {
    setStatusMsg(null);
    try {
      const res = await api.syncGmailLinkedIn();
      setStatusMsg(`Gmail synced: scanned ${res.emails_scanned} emails, processed ${res.opportunities_processed} opportunities.`);
      await loadPosts();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Gmail sync failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">LinkedIn Hiring Intelligence Ingestion</h2>
            <p className="mt-1 text-xs text-slate-400">
              Ingest via authorized Gmail LinkedIn notification emails or submit a LinkedIn post URL &amp; text directly.
            </p>
          </div>
          <button
            type="button"
            onClick={handleSyncGmail}
            className="inline-flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3.5 py-2 text-xs font-medium text-sky-300 hover:bg-sky-500/25"
          >
            <Mail className="h-4 w-4" /> Sync Gmail LinkedIn Emails
          </button>
        </div>

        <form onSubmit={handleIngest} className="mt-4 space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <input
              type="url"
              placeholder="Original LinkedIn Post URL (optional)"
              value={postUrl}
              onChange={(e) => setPostUrl(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            <input
              type="url"
              placeholder="Application URL (optional)"
              value={appUrl}
              onChange={(e) => setAppUrl(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            <input
              type="text"
              placeholder="Company Name (optional)"
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            <input
              type="text"
              placeholder="Recruiter / Author Name (optional)"
              value={recruiterName}
              onChange={(e) => setRecruiterName(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            <input
              type="text"
              placeholder="Recruiter Designation (optional)"
              value={recruiterDesig}
              onChange={(e) => setRecruiterDesig(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <textarea
            rows={3}
            required
            placeholder="Paste LinkedIn post content (e.g. 'We are hiring SDE Interns for 2027 graduates in Bengaluru...')"
            value={postContent}
            onChange={(e) => setPostContent(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              <PlusCircle className="h-4 w-4" />
              {submitting ? "Analyzing..." : "Extract & Classify Post"}
            </button>
            {statusMsg && <span className="text-xs text-indigo-300">{statusMsg}</span>}
          </div>
        </form>
      </div>

      <div className="space-y-4">
        <h3 className="text-base font-semibold text-white">
          Detected LinkedIn Hiring Posts ({posts.length})
        </h3>
        {posts.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            No LinkedIn posts detected yet. Submit a post above or sync Gmail.
          </div>
        ) : (
          posts.map((p) => (
            <div key={p.id} className="rounded-xl border border-slate-800 bg-slate-900/75 p-5">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold uppercase text-sky-400">
                      {p.company_name || "Company Unspecified"}
                    </span>
                    {p.eligibility_decision && (
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          p.eligibility_decision === "ACCEPT"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : p.eligibility_decision === "NEEDS_REVIEW"
                              ? "bg-amber-500/15 text-amber-300"
                              : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {p.eligibility_decision} ({p.category})
                      </span>
                    )}
                    {p.relevance_score !== null && (
                      <span className="text-xs text-slate-400">Score: {p.relevance_score}/100</span>
                    )}
                  </div>
                  <h4 className="mt-1 text-base font-semibold text-white">
                    {p.job_title || "Extracted LinkedIn Announcement"}
                  </h4>
                  {(p.recruiter_name || p.recruiter_designation) && (
                    <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-300">
                      <UserCheck className="h-3.5 w-3.5 text-indigo-400" />
                      <span>
                        {p.recruiter_name || "Recruiter"}
                        {p.recruiter_designation ? ` — ${p.recruiter_designation}` : ""}
                      </span>
                    </div>
                  )}
                </div>
                <span className="text-xs text-slate-500">
                  {p.ingestion_channel} • {new Date(p.detected_at).toLocaleString()}
                </span>
              </div>

              <p className="mt-3 whitespace-pre-line text-sm text-slate-300">{p.post_content}</p>
              {p.eligibility_reason && (
                <p className="mt-2 text-xs text-slate-400">AI Reason: {p.eligibility_reason}</p>
              )}

              <div className="mt-4 flex flex-wrap gap-2">
                {p.post_url && (
                  <a
                    href={p.post_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-300 hover:bg-sky-500/20"
                  >
                    Original LinkedIn Post <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
                {p.application_url && (
                  <a
                    href={p.application_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
                  >
                    Application URL <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
