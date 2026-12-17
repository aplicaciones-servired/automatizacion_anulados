import { Request, Response } from "express";
import { AuthService } from "../services/AuthService";
import { BaseController } from "./BaseController";

export class AuthController extends BaseController {
  private readonly authService: AuthService;

  constructor(authService: AuthService) {
    super();
    this.authService = authService;
    this.registerRoutes();
  }

  private registerRoutes(): void {
    this.router.get("/auth/me", this.handle(this.me.bind(this)));
    this.router.post("/login", this.handle(this.login.bind(this)));
    this.router.post("/logout", this.handle(this.logout.bind(this)));
  }

  private me(req: Request, res: Response): void {
    res.json({
      auth_required: this.authService.isAuthEnabled(),
      authenticated: this.authService.isAuthenticated(req),
    });
  }

  private login(req: Request, res: Response): void {
    if (!this.authService.isAuthEnabled()) {
      res.json({ ok: true, auth_required: false });
      return;
    }
    const password = String((req.body && req.body.password) || "");
    if (!this.authService.verifyPassword(password)) {
      res.status(401).json({ ok: false, error: "Contraseña incorrecta." });
      return;
    }
    this.authService.setSessionCookie(req, res);
    res.json({ ok: true });
  }

  private logout(req: Request, res: Response): void {
    this.authService.clearSessionCookie(req, res);
    res.json({ ok: true });
  }
}
