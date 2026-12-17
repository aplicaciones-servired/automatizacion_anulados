import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { FormatService } from "../../services/FormatService";

const STATUS_CLASS_MAP: Record<string, string> = {
  ANULADO: "bg-emerald-500/15 text-emerald-700 border-emerald-500/30 dark:text-emerald-300",
  REGISTRADO: "bg-emerald-500/15 text-emerald-700 border-emerald-500/30 dark:text-emerald-300",
  APROBADO: "bg-emerald-500/15 text-emerald-700 border-emerald-500/30 dark:text-emerald-300",
  REVISION_MANUAL: "bg-amber-500/15 text-amber-700 border-amber-500/30 dark:text-amber-300",
  DRY_RUN: "bg-amber-500/15 text-amber-700 border-amber-500/30 dark:text-amber-300",
  PENDIENTE: "bg-amber-500/15 text-amber-700 border-amber-500/30 dark:text-amber-300",
  RECHAZADO: "bg-rose-500/15 text-rose-700 border-rose-500/30 dark:text-rose-300",
  ERROR: "bg-rose-500/15 text-rose-700 border-rose-500/30 dark:text-rose-300",
  DUPLICADO: "bg-violet-500/15 text-violet-700 border-violet-500/30 dark:text-violet-300",
};

export function StatusBadge({ estado }: { estado?: string | null }) {
  const upper = String(estado || "").toUpperCase();
  const cls =
    STATUS_CLASS_MAP[upper] ||
    "bg-slate-500/12 text-slate-600 border-slate-500/25 dark:text-slate-300";
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold whitespace-nowrap ${cls}`}>
      {upper || "—"}
    </span>
  );
}

export function CopyCodeButton({
  code,
  onCopied,
}: {
  code?: string | null;
  onCopied?: (copied: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  if (!code) return <span className="text-slate-400">—</span>;

  const handleClick = async () => {
    const ok = await FormatService.copyText(code);
    if (ok) {
      setCopied(true);
      onCopied?.(code);
      window.setTimeout(() => setCopied(false), 1200);
    }
  };

  return (
    <button
      type="button"
      onClick={() => void handleClick()}
      title="Copiar código"
      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-100 px-2 py-0.5 font-mono text-[11.5px] font-semibold text-slate-700 transition hover:border-blue-500/40 hover:text-blue-600 cursor-pointer dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:text-blue-400"
    >
      <span>{code}</span>
      {copied ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3 opacity-70" />}
    </button>
  );
}
