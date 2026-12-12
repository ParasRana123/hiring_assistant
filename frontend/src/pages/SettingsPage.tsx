import React, { useEffect, useState } from "react";
import { Bell, Mail, Save, Send } from "lucide-react";
import { api, SettingsData } from "../api/client";

export const SettingsPage: React.FC = () => {
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [botToken, setBotToken] = useState("");
  const [chatId, setChatId] = useState("");
  const [tgEnabled, setTgEnabled] = useState(false);
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [emailTo, setEmailTo] = useState("");
  const [locations, setLocations] = useState("");
  const [batches, setBatches] = useState("");
  const [techs, setTechs] = useState("");
  const [atsInterval, setAtsInterval] = useState(300);
  const [careerInterval, setCareerInterval] = useState(900);
  const [gmailInterval, setGmailInterval] = useState(120);
  const [feedback, setFeedback] = useState<string | null>(null);

  const load = async () => {
    const data = await api.getSettings();
    setSettings(data);
    setChatId(data.telegram_chat_id || "");
    setTgEnabled(data.telegram_enabled);
    setEmailEnabled(data.email_notifications_enabled);
    setEmailTo(data.notification_email_to || "");
    setLocations(data.preferred_locations.join(", "));
    setBatches(data.preferred_batches.join(", "));
    setTechs(data.preferred_technologies.join(", "));
    setAtsInterval(data.ats_poll_interval_seconds);
    setCareerInterval(data.career_poll_interval_seconds);
    setGmailInterval(data.gmail_poll_interval_seconds);
  };

  useEffect(() => {
    load().catch(() => undefined);
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    const updated = await api.updateSettings({
      telegram_bot_token: botToken.trim() || undefined,
      telegram_chat_id: chatId.trim(),
      telegram_enabled: tgEnabled,
      email_notifications_enabled: emailEnabled,
      notification_email_to: emailTo.trim(),
      preferred_locations: locations.split(",").map((s) => s.trim()).filter(Boolean),
      preferred_batches: batches.split(",").map((s) => s.trim()).filter(Boolean),
      preferred_technologies: techs.split(",").map((s) => s.trim()).filter(Boolean),
      ats_poll_interval_seconds: atsInterval,
      career_poll_interval_seconds: careerInterval,
      gmail_poll_interval_seconds: gmailInterval,
    });
    setSettings(updated);
    setBotToken("");
    setFeedback("Settings saved securely.");
  };

  const handleConnectGmail = async () => {
    setFeedback(null);
    try {
      const res = await api.getGmailAuthUrl();
      window.open(res.auth_url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Gmail OAuth setup error");
    }
  };

  const handleTestTelegram = async () => {
    setFeedback(null);
    try {
      await api.testTelegram();
      setFeedback("Test alert sent to Telegram!");
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Failed to send test Telegram message");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold text-white">System Settings &amp; Integrations</h2>
        <p className="mt-1 text-sm text-slate-400">
          Configure Telegram instant alerts, Gmail OAuth 2.0, eligibility preferences, and polling frequencies.
        </p>
      </div>

      {feedback && (
        <div className="rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-4 py-2.5 text-sm text-indigo-200">
          {feedback}
        </div>
      )}

      {/* Gmail OAuth 2.0 Section */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <Mail className="mt-0.5 h-5 w-5 text-sky-400" />
          <div>
            <h3 className="text-sm font-semibold text-white">Gmail OAuth 2.0 (LinkedIn Notifications)</h3>
            <p className="mt-1 text-xs text-slate-400">
              {settings?.gmail_connected
                ? `Connected as ${settings.gmail_account_email || "authorized Google account"} (encrypted at rest).`
                : "Not connected. Place Google OAuth credentials.json in secrets/credentials.json and authorize."}
            </p>
          </div>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={handleConnectGmail}
            className="rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-500"
          >
            {settings?.gmail_connected ? "Reconnect Gmail" : "Connect Gmail OAuth"}
          </button>
          {settings?.gmail_connected && (
            <button
              type="button"
              onClick={async () => {
                await api.disconnectGmail();
                await load();
              }}
              className="rounded-lg border border-slate-700 px-3.5 py-2 text-xs text-slate-300 hover:border-rose-500/40 hover:text-rose-300"
            >
              Disconnect
            </button>
          )}
        </div>
      </div>

      <form onSubmit={handleSave} className="space-y-6">
        <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Bell className="h-5 w-5 text-emerald-400" />
              <h3 className="text-sm font-semibold text-white">Telegram &amp; Email Alerts</h3>
            </div>
            <button
              type="button"
              onClick={handleTestTelegram}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
            >
              <Send className="h-3.5 w-3.5" /> Test Telegram Alert
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs text-slate-400 mb-1">
                Telegram Bot Token {settings?.telegram_configured ? "(stored encrypted)" : ""}
              </label>
              <input
                type="password"
                placeholder="Paste new bot token from @BotFather..."
                value={botToken}
                onChange={(e) => setBotToken(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Telegram Chat ID</label>
              <input
                type="text"
                placeholder="e.g. 123456789"
                value={chatId}
                onChange={(e) => setChatId(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Optional Notification Email</label>
              <input
                type="email"
                placeholder="you@example.com"
                value={emailTo}
                onChange={(e) => setEmailTo(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div className="flex flex-col justify-end gap-2">
              <label className="flex items-center gap-2 text-xs text-slate-200">
                <input
                  type="checkbox"
                  checked={tgEnabled}
                  onChange={(e) => setTgEnabled(e.target.checked)}
                />
                Enable Instant Telegram Alerts (ACCEPT opportunities only)
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-200">
                <input
                  type="checkbox"
                  checked={emailEnabled}
                  onChange={(e) => setEmailEnabled(e.target.checked)}
                />
                Enable Optional Gmail Alerts
              </label>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Target Profile &amp; Polling Frequency</h3>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Preferred Locations (comma-separated)</label>
              <input
                type="text"
                value={locations}
                onChange={(e) => setLocations(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Target Graduation Batches</label>
              <input
                type="text"
                value={batches}
                onChange={(e) => setBatches(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-xs text-slate-400 mb-1">Preferred Technologies</label>
              <input
                type="text"
                value={techs}
                onChange={(e) => setTechs(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">ATS Poll Interval (seconds)</label>
              <input
                type="number"
                min={60}
                value={atsInterval}
                onChange={(e) => setAtsInterval(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">Gmail Poll Interval (seconds)</label>
              <input
                type="number"
                min={30}
                value={gmailInterval}
                onChange={(e) => setGmailInterval(Number(e.target.value))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
            </div>
          </div>

          <button
            type="submit"
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Save className="h-4 w-4" /> Save Settings
          </button>
        </div>
      </form>
    </div>
  );
};
