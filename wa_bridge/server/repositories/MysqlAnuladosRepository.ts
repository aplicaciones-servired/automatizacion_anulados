import { DatabaseManager } from "../config/DatabaseManager";
import { AnuladoJamundiModel, AnuladoYumboModel, getModelForZona } from "../models/AnuladoMysqlModel";

export interface MysqlHealthSummary {
  configured: boolean;
  connected: boolean;
  engine: "sequelize-mysql2";
  jamundi_count: number;
  yumbo_count: number;
  error?: string;
}

export class MysqlAnuladosRepository {
  private readonly db: DatabaseManager;

  constructor(db: DatabaseManager) {
    this.db = db;
  }

  async healthSummary(): Promise<MysqlHealthSummary> {
    if (!this.db.isConfigured()) {
      return {
        configured: false,
        connected: false,
        engine: "sequelize-mysql2",
        jamundi_count: 0,
        yumbo_count: 0,
      };
    }

    try {
      const ok = await this.db.authenticate();
      if (!ok) {
        return {
          configured: false,
          connected: false,
          engine: "sequelize-mysql2",
          jamundi_count: 0,
          yumbo_count: 0,
        };
      }
      const [jamundiCount, yumboCount] = await Promise.all([
        AnuladoJamundiModel.count(),
        AnuladoYumboModel.count(),
      ]);
      return {
        configured: true,
        connected: true,
        engine: "sequelize-mysql2",
        jamundi_count: jamundiCount,
        yumbo_count: yumboCount,
      };
    } catch (err) {
      return {
        configured: true,
        connected: false,
        engine: "sequelize-mysql2",
        jamundi_count: 0,
        yumbo_count: 0,
        error: err instanceof Error ? err.message : String(err),
      };
    }
  }

  async findRecentByZona(zona: string, limit = 25): Promise<Record<string, unknown>[]> {
    const ok = await this.db.authenticate();
    if (!ok) return [];
    const ModelCls = getModelForZona(zona);
    const rows = await ModelCls.findAll({
      order: [["CODIGO", "DESC"]],
      limit: Math.max(1, Math.min(limit, 200)),
      raw: true,
    });
    return rows as unknown as Record<string, unknown>[];
  }
}
