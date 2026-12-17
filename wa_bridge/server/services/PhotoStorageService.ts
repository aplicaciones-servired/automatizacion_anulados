import crypto from "crypto";
import fs from "fs";
import path from "path";

export class PhotoStorageService {
  private readonly getFotosDir: () => string;

  constructor(getFotosDir: () => string) {
    this.getFotosDir = getFotosDir;
  }

  parseImageDataUrl(dataUrl: unknown): { buffer: Buffer; ext: string } {
    const raw = String(dataUrl || "").trim();
    const match = /^data:image\/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\r\n]+)$/i.exec(raw);
    if (!match) {
      throw new Error("Formato de imagen inválido. Use PNG, JPG o WEBP.");
    }
    const subType = match[1].toLowerCase();
    const ext = subType === "png" ? ".png" : subType === "webp" ? ".webp" : ".jpg";
    const buffer = Buffer.from(match[2].replace(/\s+/g, ""), "base64");
    if (!buffer.length) {
      throw new Error("La imagen enviada está vacía.");
    }
    if (buffer.length > 12 * 1024 * 1024) {
      throw new Error("La imagen supera el tamaño máximo permitido (12 MB).");
    }
    return { buffer, ext };
  }

  saveTempOrPersistent(prefix: string, dataUrl: unknown): { fileName: string; fullPath: string; uniqueId: string } {
    const { buffer, ext } = this.parseImageDataUrl(dataUrl);
    const fotosDir = path.resolve(this.getFotosDir());
    fs.mkdirSync(fotosDir, { recursive: true });
    const uniqueId = `${Date.now()}_${crypto.randomBytes(4).toString("hex")}`;
    const fileName = `${prefix}_${uniqueId}${ext}`;
    const fullPath = path.join(fotosDir, fileName);
    fs.writeFileSync(fullPath, buffer);
    return { fileName, fullPath, uniqueId };
  }

  resolveExistingPhoto(rawName: string): { fullPath: string; mimeType: string } | null {
    const decodedName = decodeURIComponent(rawName || "");
    if (
      !decodedName ||
      path.basename(decodedName) !== decodedName ||
      decodedName.includes("..") ||
      decodedName.includes("/") ||
      decodedName.includes("\\")
    ) {
      return null;
    }
    const fotosDir = path.resolve(this.getFotosDir());
    const fullPath = path.resolve(fotosDir, decodedName);
    if (!fullPath.startsWith(fotosDir + path.sep) || !fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
      return null;
    }
    const ext = path.extname(fullPath).toLowerCase();
    const mimeType = ext === ".png" ? "image/png" : ext === ".webp" ? "image/webp" : "image/jpeg";
    return { fullPath, mimeType };
  }
}
