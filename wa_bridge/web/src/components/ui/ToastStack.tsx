import { X } from "lucide-react";
import type { ToastKind, ToastMessage } from "../../types/api";

const BORDER_MAP: Record<ToastKind, string> = {
  info: "border-l-blue-500",
  ok: "border-l-emerald-500",
  warn: "border-l-amber-500",
  err: "border-l-rose-500",
};

export function ToastStack({
  toasts,
  onDismiss,
}: {
  toasts: ToastMessage[];
  onDismiss: (id: number) => void;
}) {
  if (toasts.length === 0) return null;
  return (
    <div className="fixed right-4 bottom-4 z-50 flex max-w-sm flex-col gap-2">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`flex items-start justify-between gap-2 rounded-xl border border-slate-200 border-l-4 ${BORDER_MAP[t.kind]} bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-800 shadow-lg dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100`}
        >
          <span>{t.message}</span>
          <button
            type="button"
            onClick={() => onDismiss(t.id)}
            className="text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
