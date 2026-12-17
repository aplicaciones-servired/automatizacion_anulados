import crypto from "crypto";
import { NextFunction, Request, Response } from "express";
import { DashboardConfig } from "../types/DashboardTypes";

const COOKIE_NAME = "bot_anulados_session";
const SESSION_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export class AuthService {
  private readonly config: DashboardConfig;
  private readonly sessionSecret: Buffer;

  constructor(config: DashboardConfig) {
    this.config = config;
    this.sessionSecret = crypto.randomBytes(32);
  }

  isAuthEnabled(): boolean {
    return Boolean(this.config.dashboard_password && String(this.config.dashboard_password).length > 0);
  }

  verifyPassword(password: string): boolean {
    const givenHash = AuthService.sha256Digest(password || "");
    const expectedHash = AuthService.sha256Digest(this.config.dashboard_password || "");
    return crypto.timingSafeEqual(givenHash, expectedHash);
  }

  private static sha256Digest(text: string): Buffer {
    return crypto.createHash("sha256").update(String(text || ""), "utf8").digest();
  }

  signSession(expMs: number = Date.now() + SESSION_TTL_MS): string {
    const payload = String(expMs);
    const sig = crypto.createHmac("sha256", this.sessionSecret).update(payload).digest("hex");
    return `${payload}.${sig}`;
  }

  verifySession(token: string | undefined): boolean {
    if (!token || typeof token !== "string") return false;
    const parts = token.split(".");
    if (parts.length !== 2) return false;
    const [expStr, sigHex] = parts;
    const expMs = Number(expStr);
    if (!Number.isFinite(expMs) || expMs < Date.now()) return false;
    const expected = crypto.createHmac("sha256", this.sessionSecret).update(expStr).digest("hex");
    const a = Buffer.from(sigHex, "utf8");
    const b = Buffer.from(expected, "utf8");
    if (a.length !== b.length) return false;
    return crypto.timingSafeEqual(a, b);
  }

  isAuthenticated(req: Request): boolean {
    if (!this.isAuthEnabled()) return true;
    const cookies = (req as Request & { cookies?: Record<string, string> }).cookies || {};
    return this.verifySession(cookies[COOKIE_NAME]);
  }

  private isSecureRequest(req: Request): boolean {
    const fwdProto = String(req.headers["x-forwarded-proto"] || "").split(",")[0].trim().toLowerCase();
    return fwdProto === "https" || Boolean(req.socket && (req.socket as { encrypted?: boolean }).encrypted);
  }

  setSessionCookie(req: Request, res: Response): void {
    const token = this.signSession();
    res.cookie(COOKIE_NAME, token, {
      httpOnly: true,
      sameSite: "lax",
      path: "/",
      maxAge: SESSION_TTL_MS,
      secure: this.isSecureRequest(req),
    });
  }

  clearSessionCookie(req: Request, res: Response): void {
    res.clearCookie(COOKIE_NAME, {
      httpOnly: true,
      sameSite: "lax",
      path: "/",
      secure: this.isSecureRequest(req),
    });
  }

  requireAuth(): (req: Request, res: Response, next: NextFunction) => void {
    return (req: Request, res: Response, next: NextFunction) => {
      if (this.isAuthenticated(req)) {
        next();
        return;
      }
      res.status(401).json({ error: "No autorizado. Inicia sesión primero." });
    };
  }
}
