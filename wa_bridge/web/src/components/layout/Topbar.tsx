import { LogOut, Moon, Pause, Play, QrCode, RefreshCw, RotateCcw, Sun } from "lucide-react";
import { FormatService } from "../../services/FormatService";
import type { ThemeMode } from "../../services/ThemeService";
import type { BotStatus, ControlAction } from "../../types/api";

interface TopbarProps {
  title: string;
  status: BotStatus | null;
  sseConnected: boolean;
  theme: ThemeMode;
  authRequired: boolean;
  onToggleTheme: () => void;
  onControl: (action: ControlAction, confirmMsg?: string) => void;
  onLogout: () => void;
}

export function Topbar({
  title,
  status,
  sseConnected,
  theme,
  authRequired,
  onToggleTheme,
  onControl,
  onLogout,
}: TopbarProps) {
  const s = String(status?.status || "starting").toLowerCase();
  let waLabel = s;
  let waCls = "bg-slate-500/15 text-slate-600 border-slate-500/25 dark:text-slate-300";
  if (status?.paused) {
    waLabel = `Pausado (${s})`;
    waCls = "bg-amber-500/15 text-amber-700 border-amber-500/30 dark:text-amber-300";
  } else if (s === "ready") {
    waLabel = "WhatsApp Listo";
    waCls = "bg-emerald-500/15 text-emerald-700 border-emerald-500/30 dark:text-emerald-300";
  } else if (s === "qr") {
    waLabel = "Esperando QR";
    waCls = "bg-amber-500/15 text-amber-700 border-amber-500/30 dark:text-amber-300";
  } else if (s === "authenticated" || s === "starting") {
    waLabel = s === "authenticated" ? "Autenticado" : "Iniciando";
    waCls = "bg-blue-500/15 text-blue-700 border-blue-500/30 dark:text-blue-300";
  } else if (s === "disconnected" || s === "auth_failure" || s === "error") {
    waLabel = "Desconectado";
    waCls = "bg-rose-500/15 text-rose-700 border-rose-500/30 dark:text-rose-300";
  }

  const cfg = status?.config || {};

  return (
    <header className="mx-auto flex w-full max-w-[1460px] flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="flex items-center gap-2.5 pr-1">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-sky-500 text-white shadow-sm">
            <svg className="h-5 w-5" viewBox="0 0 64 64" aria-hidden="true">
              <path
                d="M18 14h20l8 8v28a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4V18a4 4 0 0 1 4-4z"
                fill="none"
                stroke="#ffffff"
                strokeWidth="4"
                strokeLinejoin="round"
              />
              <path
                d="M23 36l6 6 13-13"
                fill="none"
                stroke="#34d399"
                strokeWidth="5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          <div>
            <div className="text-sm font-bold leading-tight text-slate-900 dark:text-white">Bot Anulados</div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">{title}</div>
          </div>
        </div>

        <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${waCls}`}>
          <span className="h-2 w-2 rounded-full bg-current" />
          {waLabel}
        </span>

        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
            sseConnected
              ? "border-emerald-500/30 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
              : "border-rose-500/30 bg-rose-500/15 text-rose-700 dark:text-rose-300"
          }`}
        >
          <span className="h-2 w-2 rounded-full bg-current" />
          {sseConnected ? "En vivo" : "Reconectando"}
        </span>

        <span
          className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
            cfg.dry_run
              ? "border-amber-500/30 bg-amber-500/15 text-amber-700 dark:text-amber-300"
              : "border-blue-500/30 bg-blue-500/15 text-blue-700 dark:text-blue-300"
          }`}
        >
          {cfg.backend_mode || "DB"} · {cfg.dry_run ? "DRY_RUN" : "PRODUCCIÓN"}
        </span>

        <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
          Uptime: <strong>{FormatService.uptime(status?.uptime_sec)}</strong>
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onToggleTheme} className="btn-ui">
          {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          {theme === "dark" ? "Claro" : "Oscuro"}
        </button>

        <button
          type="button"
          onClick={() => onControl(status?.paused ? "resume" : "pause")}
          className={status?.paused ? "btn-ok-ui" : "btn-warn-ui"}
        >
          {status?.paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
          {status?.paused ? "Reanudar" : "Pausar"}
        </button>

        <button type="button" onClick={() => onControl("catchup")} className="btn-ui">
          <RefreshCw className="h-3.5 w-3.5" />
          Barrido ahora
        </button>

        <button
          type="button"
          onClick={() => onControl("logout", "¿Cerrar sesión actual de WhatsApp y generar un nuevo código QR?")}
          className="btn-ui"
        >
          <QrCode className="h-3.5 w-3.5" />
          Nuevo QR
        </button>

        <button
          type="button"
          onClick={() => onControl("restart", "¿Reiniciar el cliente de WhatsApp ahora?")}
          className="btn-err-ui"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          Reiniciar
        </button>

        {authRequired && (
          <button type="button" onClick={onLogout} className="btn-ui">
            <LogOut className="h-3.5 w-3.5" />
            Salir
          </button>
        )}
      </div>
    </header>
  );
}
