import fs from "fs";
import path from "path";
import { Sequelize } from "sequelize";
import { initAnuladoMysqlModels } from "../models/AnuladoMysqlModel";

interface MysqlEnvConfig {
  host: string;
  port: number;
  database: string;
  user: string;
  password: string;
}

export class DatabaseManager {
  private readonly cfg: MysqlEnvConfig;
  private sequelize: Sequelize | null = null;
  private initialized = false;

  constructor(envFilePath?: string) {
    const fileEnv = DatabaseManager.readEnvFile(
      envFilePath || path.resolve(__dirname, "..", "..", "..", ".env")
    );
    const getVar = (name: string): string => String(process.env[name] || fileEnv[name] || "").trim();

    this.cfg = {
      host: getVar("MYSQL_HOST"),
      port: Number(getVar("MYSQL_PORT") || 3306),
      database: getVar("MYSQL_DB"),
      user: getVar("MYSQL_USER"),
      password: getVar("MYSQL_PASS"),
    };
  }

  private static readEnvFile(filePath: string): Record<string, string> {
    if (!fs.existsSync(filePath)) return {};
    const out: Record<string, string> = {};
    try {
      const lines = fs.readFileSync(filePath, "utf8").split(/\r?\n/);
      for (const raw of lines) {
        const line = raw.trim();
        if (!line || line.startsWith("#")) continue;
        const eq = line.indexOf("=");
        if (eq <= 0) continue;
        const key = line.slice(0, eq).trim();
        let val = line.slice(eq + 1).trim();
        if (
          (val.startsWith('"') && val.endsWith('"')) ||
          (val.startsWith("'") && val.endsWith("'"))
        ) {
          val = val.slice(1, -1);
        }
        out[key] = val;
      }
    } catch {
      return {};
    }
    return out;
  }

  isConfigured(): boolean {
    return Boolean(this.cfg.host && this.cfg.database && this.cfg.user && this.cfg.password);
  }

  getSequelize(): Sequelize | null {
    if (!this.isConfigured()) return null;
    if (!this.sequelize) {
      this.sequelize = new Sequelize(this.cfg.database, this.cfg.user, this.cfg.password, {
        host: this.cfg.host,
        port: this.cfg.port,
        dialect: "mysql",
        logging: false,
        pool: { max: 4, min: 0, idle: 10000, acquire: 15000 },
      });
    }
    if (!this.initialized) {
      initAnuladoMysqlModels(this.sequelize);
      this.initialized = true;
    }
    return this.sequelize;
  }

  async authenticate(): Promise<boolean> {
    const seq = this.getSequelize();
    if (!seq) return false;
    await seq.authenticate();
    return true;
  }

  async close(): Promise<void> {
    if (this.sequelize) {
      await this.sequelize.close().catch(() => undefined);
      this.sequelize = null;
      this.initialized = false;
    }
  }
}
