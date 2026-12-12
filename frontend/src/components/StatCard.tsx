import React from "react";

interface StatCardProps {
  label: string;
  value: number | string;
  subtitle?: string;
  accent?: string;
}

export const StatCard: React.FC<StatCardProps> = ({
  label,
  value,
  subtitle,
  accent = "text-white",
}) => (
  <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-4">
    <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{label}</div>
    <div className={`mt-2 text-2xl font-bold ${accent}`}>{value}</div>
    {subtitle && <div className="mt-1 text-xs text-slate-500">{subtitle}</div>}
  </div>
);
