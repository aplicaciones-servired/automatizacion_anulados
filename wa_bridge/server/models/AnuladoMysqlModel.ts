import { DataTypes, Model, Sequelize } from "sequelize";

export interface AnuladoMysqlAttributes {
  CODIGO: number;
  FECHA: string;
  HORA: string;
  SERIE: string;
  CONSECUTIVO: string;
  LOTERIA: string;
  HORA_FINAL: string;
  VALOR: string;
  UTILIDAD_C: string;
  DOCUMENTO_C: string;
  NOMBRE_C: string;
  MOTIVO: string;
  HORA_CONSULTA: string;
  LOGIN: string;
  ESTADO: string;
  CREADOR_R: string;
  ESTADO_ENTREGA: string;
  NOTA: string | null;
  OBSERVACIONES_REGISTRO: string | null;
  FECHA_ACTUALIZACION: Date | null;
}

const ANULADO_COLUMNS = {
  CODIGO: { type: DataTypes.INTEGER, primaryKey: true, autoIncrement: true },
  FECHA: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  HORA: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  SERIE: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  CONSECUTIVO: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  LOTERIA: { type: DataTypes.STRING(255), allowNull: false, defaultValue: "" },
  HORA_FINAL: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  VALOR: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "0" },
  UTILIDAD_C: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "0" },
  DOCUMENTO_C: { type: DataTypes.STRING(500), allowNull: false, defaultValue: "" },
  NOMBRE_C: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  MOTIVO: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  HORA_CONSULTA: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  LOGIN: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  ESTADO: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  CREADOR_R: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "" },
  ESTADO_ENTREGA: { type: DataTypes.STRING(200), allowNull: false, defaultValue: "P" },
  NOTA: { type: DataTypes.TEXT, allowNull: true },
  OBSERVACIONES_REGISTRO: { type: DataTypes.TEXT, allowNull: true },
  FECHA_ACTUALIZACION: { type: DataTypes.DATE, allowNull: true },
};

export class AnuladoJamundiModel extends Model<AnuladoMysqlAttributes> {}
export class AnuladoYumboModel extends Model<AnuladoMysqlAttributes> {}

export function initAnuladoMysqlModels(sequelize: Sequelize): {
  jamundi: typeof AnuladoJamundiModel;
  yumbo: typeof AnuladoYumboModel;
} {
  AnuladoJamundiModel.init(ANULADO_COLUMNS, {
    sequelize,
    modelName: "AnuladoJamundi",
    tableName: "ANULADOS_NEW_JAMUNDI",
    timestamps: false,
  });

  AnuladoYumboModel.init(ANULADO_COLUMNS, {
    sequelize,
    modelName: "AnuladoYumbo",
    tableName: "ANULADOS_NEW_YUMBO",
    timestamps: false,
  });

  return { jamundi: AnuladoJamundiModel, yumbo: AnuladoYumboModel };
}

export function getModelForZona(zona: string): typeof AnuladoJamundiModel | typeof AnuladoYumboModel {
  return String(zona) === "39627" ? AnuladoYumboModel : AnuladoJamundiModel;
}
