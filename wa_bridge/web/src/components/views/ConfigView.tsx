import { Database, Save } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { DashboardApiService } from "../../services/DashboardApiService";
import type { AlertSettings, BotConfig, MysqlHealthResponse, ToastKind } from "../../types/api";
import { Card } from "../ui/Card";
import { PdvCatalogPanel } from "./config/PdvCatalogPanel";

interface ConfigViewProps {
  api: DashboardApiService;
  active: boolean;
  onConfigSaved: () => Promise<void>;
  onNotify: (msg: string, kind?: ToastKind) => void;
}

const DEFAULT_MODELS = [
  "gemini-4-hydrogen",
  "gemini-4-carbon",
  "gemini-3.5-flash-lite",
  "gemini-3.8-flash",
  "gemini-3.6-flash",
  "gemini-3.1-flash-lite",
];

export function ConfigView({ api, active, onConfigSaved, onNotify }: ConfigViewProps) {
  const [botCfg, setBotCfg] = useState<BotConfig>({});
  const [dryRun, setDryRun] = useState(false);
  const [geminiModel, setGeminiModel] = useState(DEFAULT_MODELS[0]);
  const [geminiKey, setGeminiKey] = useState("");
  const [dbUserLabel, setDbUserLabel] = useState("BOT_ANULADOS");
  const [minConf, setMinConf] = useState(0.75);
  const [priceTol, setPriceTol] = useState(0);
  const [followupSec, setFollowupSec] = useState(6);
  const [lastOnStart, setLastOnStart] = useState(2);
  const [groupServired, setGroupServired] = useState("");
  const [groupMultired, setGroupMultired] = useState("");
  const [reqAnulado, setReqAnulado] = useState(true);
  const [reqPrice, setReqPrice] = useState(true);
  const [ownPhotos, setOwnPhotos] = useState(false);
  const [replyDry, setReplyDry] = useState(false);
  const [dashPass, setDashPass] = useState("");
  const [clearDashPass, setClearDashPass] = useState(false);
  const [savingBot, setSavingBot] = useState(false);

  const [alerts, setAlerts] = useState<AlertSettings>({ primary: "", offhours_39628: "", offhours_39627: "" });
  const [savingAlerts, setSavingAlerts] = useState(false);
  const [mysqlHealth, setMysqlHealth] = useState<MysqlHealthResponse | null>(null);

  const applyBotCfg = (cfg: BotConfig) => {
    setBotCfg(cfg);
    setDryRun(Boolean(cfg.dry_run));
    setGeminiModel(cfg.gemini_model || DEFAULT_MODELS[0]);
    setDbUserLabel(cfg.bot_db_user_label || "BOT_ANULADOS");
    setMinConf(Number(cfg.min_confidence ?? 0.75));
    setPriceTol(Number(cfg.price_tolerance_cop ?? 0));
    setFollowupSec(Number(cfg.wa_followup_text_seconds ?? 6));
    setLastOnStart(Number(cfg.wa_process_last_on_start ?? 2));
    const groups = cfg.wa_groups || {};
    setGroupServired(
      cfg.wa_group_servired || Object.entries(groups).find(([, z]) => String(z) === "39628")?.[0] || ""
    );
    setGroupMultired(
      cfg.wa_group_multired || Object.entries(groups).find(([, z]) => String(z) === "39627")?.[0] || ""
    );
    setReqAnulado(cfg.require_anulado_mark !== false);
    setReqPrice(Boolean(cfg.require_price_match));
    setOwnPhotos(Boolean(cfg.wa_process_own_photos));
    setReplyDry(Boolean(cfg.wa_reply_in_dry_run));
  };

  useEffect(() => {
    if (!active) return;
    void api.getBotSettings().then((r) => applyBotCfg(r.config)).catch(() => undefined);
    void api.getAlertSettings().then((r) => setAlerts(r.settings)).catch(() => undefined);
    void api.getMysqlHealth().then(setMysqlHealth).catch(() => undefined);
  }, [active]);

  const handleSaveBot = async (e: FormEvent) => {
    e.preventDefault();
    setSavingBot(true);
    try {
      const res = await api.saveBotSettings({
        dry_run: dryRun,
        gemini_model: geminiModel,
        gemini_api_key: geminiKey.trim(),
        bot_db_user_label: dbUserLabel.trim(),
        min_confidence: minConf,
        price_tolerance_cop: priceTol,
        wa_followup_text_seconds: followupSec,
        wa_process_last_on_start: lastOnStart,
        wa_group_servired: groupServired.trim(),
        wa_group_multired: groupMultired.trim(),
        require_anulado_mark: reqAnulado,
        require_price_match: reqPrice,
        wa_process_own_photos: ownPhotos,
        wa_reply_in_dry_run: replyDry,
        dashboard_password: dashPass,
        clear_dashboard_password: clearDashPass,
      });
      setGeminiKey("");
      setDashPass("");
      setClearDashPass(false);
      applyBotCfg(res.config);
      await onConfigSaved();
      onNotify("Configuración guardada y aplicada en vivo", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    } finally {
      setSavingBot(false);
    }
  };

  const handleSaveAlerts = async (e: FormEvent) => {
    e.preventDefault();
    setSavingAlerts(true);
    try {
      const res = await api.saveAlertSettings({
        primary: alerts.primary.trim(),
        offhours_39628: alerts.offhours_39628.trim(),
        offhours_39627: alerts.offhours_39627.trim(),
      });
      setAlerts(res.settings);
      await onConfigSaved();
      onNotify("Números de alerta guardados", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : String(err), "err");
    } finally {
      setSavingAlerts(false);
    }
  };

  const models = Array.from(new Set([...(botCfg.gemini_model ? [botCfg.gemini_model] : []), ...(botCfg.available_gemini_models || DEFAULT_MODELS)]));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card
          title="Parámetros del Bot"
          subtitle="Los cambios se guardan en SQLite y aplican en tiempo real."
          actions={
            mysqlHealth && (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${
                  mysqlHealth.connected
                    ? "border-emerald-500/30 bg-emerald-500/12 text-emerald-600 dark:text-emerald-300"
                    : "border-slate-300 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                }`}
              >
                <Database className="h-3 w-3" />
                {mysqlHealth.connected
                  ? `Sequelize OK (${mysqlHealth.jamundi_count} Jamundí · ${mysqlHealth.yumbo_count} Yumbo)`
                  : mysqlHealth.configured
                    ? "Sequelize sin conexión"
                    : "Sequelize MySQL no configurado"}
              </span>
            )
          }
        >
          <form onSubmit={(e) => void handleSaveBot(e)} className="space-y-3">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Modo operación</label>
                <select
                  className="input-ui"
                  value={dryRun ? "true" : "false"}
                  onChange={(e) => setDryRun(e.target.value === "true")}
                >
                  <option value="false">PRODUCCIÓN (anulaciones reales)</option>
                  <option value="true">SIMULACIÓN (DRY_RUN)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Modelo Gemini</label>
                <select className="input-ui" value={geminiModel} onChange={(e) => setGeminiModel(e.target.value)}>
                  {models.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Nueva API Key Gemini (opcional)</label>
                <input
                  type="password"
                  className="input-ui"
                  value={geminiKey}
                  onChange={(e) => setGeminiKey(e.target.value)}
                  placeholder={botCfg.gemini_api_key_hint || "Sin cambios"}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Usuario registro BD</label>
                <input className="input-ui" value={dbUserLabel} onChange={(e) => setDbUserLabel(e.target.value)} />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Confianza mín.</label>
                <input
                  type="number"
                  step={0.05}
                  min={0.1}
                  max={1}
                  className="input-ui"
                  value={minConf}
                  onChange={(e) => setMinConf(Number(e.target.value))}
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Tolerancia ($)</label>
                <input
                  type="number"
                  min={0}
                  step={50}
                  className="input-ui"
                  value={priceTol}
                  onChange={(e) => setPriceTol(Number(e.target.value))}
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Espera msg (s)</label>
                <input
                  type="number"
                  min={0}
                  max={60}
                  className="input-ui"
                  value={followupSec}
                  onChange={(e) => setFollowupSec(Number(e.target.value))}
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-semibold text-slate-500">Barrido inicio</label>
                <input
                  type="number"
                  min={0}
                  max={50}
                  className="input-ui"
                  value={lastOnStart}
                  onChange={(e) => setLastOnStart(Number(e.target.value))}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Grupo WA SERVIRED (39628)</label>
                <input className="input-ui" value={groupServired} onChange={(e) => setGroupServired(e.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Grupo WA MULTIRED (39627)</label>
                <input className="input-ui" value={groupMultired} onChange={(e) => setGroupMultired(e.target.value)} />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
              <label className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={reqAnulado} onChange={(e) => setReqAnulado(e.target.checked)} />
                Exigir marca ANULADO/ANULAR
              </label>
              <label className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={reqPrice} onChange={(e) => setReqPrice(e.target.checked)} />
                Exigir coincidencia exacta de precio
              </label>
              <label className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={ownPhotos} onChange={(e) => setOwnPhotos(e.target.checked)} />
                Procesar fotos propias
              </label>
              <label className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={replyDry} onChange={(e) => setReplyDry(e.target.checked)} />
                Responder en grupo en DRY_RUN
              </label>
            </div>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-500">Nueva contraseña panel (opcional)</label>
                <input
                  type="password"
                  className="input-ui"
                  value={dashPass}
                  onChange={(e) => setDashPass(e.target.value)}
                  placeholder="Sin cambios"
                />
              </div>
              <label className="flex cursor-pointer items-center gap-2 pt-5 text-xs">
                <input type="checkbox" checked={clearDashPass} onChange={(e) => setClearDashPass(e.target.checked)} />
                Desactivar contraseña del panel
              </label>
            </div>

            <div className="flex justify-end">
              <button type="submit" disabled={savingBot} className="btn-primary-ui">
                <Save className="h-3.5 w-3.5" /> {savingBot ? "Guardando..." : "Guardar configuración"}
              </button>
            </div>
          </form>
        </Card>

        <Card
          title="Alertas Privadas de WhatsApp"
          subtitle={alerts.schedule_label || "Horario principal vs. fuera de horario"}
        >
          <form onSubmit={(e) => void handleSaveAlerts(e)} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">
                WhatsApp Principal (Lun–Sáb 08:00–12:00 y 14:00–18:00)
              </label>
              <input
                className="input-ui"
                value={alerts.primary}
                onChange={(e) => setAlerts({ ...alerts, primary: e.target.value })}
                placeholder="3242675789"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">
                Fuera de horario SERVIRED / Jamundí (39628)
              </label>
              <input
                className="input-ui"
                value={alerts.offhours_39628}
                onChange={(e) => setAlerts({ ...alerts, offhours_39628: e.target.value })}
                placeholder="3166166514"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-500">
                Fuera de horario MULTIRED / Yumbo (39627)
              </label>
              <input
                className="input-ui"
                value={alerts.offhours_39627}
                onChange={(e) => setAlerts({ ...alerts, offhours_39627: e.target.value })}
                placeholder="3188095393"
              />
            </div>
            <div className="flex justify-end">
              <button type="submit" disabled={savingAlerts} className="btn-primary-ui">
                <Save className="h-3.5 w-3.5" /> {savingAlerts ? "Guardando..." : "Guardar números de alerta"}
              </button>
            </div>
          </form>
        </Card>
      </div>

      <PdvCatalogPanel api={api} active={active} onNotify={onNotify} />
    </div>
  );
}
