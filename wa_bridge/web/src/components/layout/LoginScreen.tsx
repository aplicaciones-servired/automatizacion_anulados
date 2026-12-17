import { Lock } from "lucide-react";
import { type FormEvent, useState } from "react";

export function LoginScreen({ onLogin }: { onLogin: (password: string) => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      await onLogin(password);
      setPassword("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6 dark:bg-slate-950">
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-xl dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="mb-6 flex items-center gap-3.5">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 to-sky-500 text-white shadow-md shadow-blue-600/25">
            <Lock className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-900 dark:text-white">Bot Anulados</h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">Panel Operativo · Servired &amp; Multired</p>
          </div>
        </div>

        <label className="mb-1.5 block text-xs font-semibold text-slate-600 dark:text-slate-300" htmlFor="login-password">
          Contraseña del panel
        </label>
        <input
          id="login-password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Ingresa la contraseña"
          autoComplete="current-password"
          required
          className="input-ui mb-3"
        />

        {error && <p className="mb-3 text-xs font-medium text-rose-500">{error}</p>}

        <button type="submit" disabled={loading} className="btn-primary-ui w-full py-2.5 text-sm">
          {loading ? "Validando..." : "Entrar al panel"}
        </button>
      </form>
    </div>
  );
}
