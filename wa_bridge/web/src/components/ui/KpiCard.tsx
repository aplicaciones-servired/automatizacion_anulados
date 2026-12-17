import type { ReactNode } from "react";

export type KpiTone = "blue" | "emerald" | "amber" | "rose" | "violet";

const TONE_CLASSES: Record<KpiTone, string> = {
  blue: "bg-blue-500/12 text-blue-600 dark:text-blue-400",
  emerald: "bg-emerald-500/12 text-emerald-600 dark:text-emerald-400",
  amber: "bg-amber-500/12 text-amber-600 dark:text-amber-400",
  rose: "bg-rose-500/12 text-rose-600 dark:text-rose-400",
  violet: "bg-violet-500/12 text-violet-600 dark:text-violet-400",
};

interface KpiCardProps {
  label: string;
  value: string | number;
  sub?: string;
  icon: ReactNode;
  tone?: KpiTone;
}

export function KpiCard({ label, value, sub, icon, tone = "blue" }: KpiCardProps) {
  return (
    <div className="flex flex-col gap-2.5 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/80">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">{label}</span>
        <span className={`flex h-8 w-8 items-center justify-center rounded-xl ${TONE_CLASSES[tone]}`}>{icon}</span>
      </div>
      <div className="text-2xl font-extrabold tracking-tight text-slate-900 dark:text-white">{value}</div>
      {sub && <div className="text-xs text-slate-500 dark:text-slate-400">{sub}</div>}
    </div>
  );
}
