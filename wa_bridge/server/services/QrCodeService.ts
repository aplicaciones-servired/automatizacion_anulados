import os from "os";

// eslint-disable-next-line @typescript-eslint/no-var-requires
const QRCode = require("qrcode-terminal/vendor/QRCode");
// eslint-disable-next-line @typescript-eslint/no-var-requires
const QRErrorCorrectLevel = require("qrcode-terminal/vendor/QRCode/QRErrorCorrectLevel");

export class QrCodeService {
  private cachedRaw = "";
  private cachedSvg = "";

  getSvg(qrRaw: string): string {
    if (!qrRaw) {
      this.cachedRaw = "";
      this.cachedSvg = "";
      return "";
    }
    if (qrRaw !== this.cachedRaw) {
      this.cachedRaw = qrRaw;
      try {
        this.cachedSvg = QrCodeService.generateQrSvg(qrRaw);
      } catch {
        this.cachedSvg = "";
      }
    }
    return this.cachedSvg;
  }

  static generateQrSvg(qrText: string): string {
    if (!qrText) return "";
    const qr = new QRCode(-1, QRErrorCorrectLevel.L);
    qr.addData(String(qrText));
    qr.make();
    const count = qr.getModuleCount();
    const margin = 3;
    const size = count + margin * 2;
    const pathParts: string[] = [];
    for (let r = 0; r < count; r += 1) {
      for (let c = 0; c < count; c += 1) {
        if (qr.isDark(r, c)) {
          pathParts.push(`M${c + margin},${r + margin}h1v1h-1z`);
        }
      }
    }
    return (
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size}" ` +
      `shape-rendering="crispEdges" role="img" aria-label="Código QR de WhatsApp">` +
      `<rect width="${size}" height="${size}" fill="#ffffff"/>` +
      `<path d="${pathParts.join("")}" fill="#0f172a"/>` +
      `</svg>`
    );
  }

  static getAccessUrls(host: string, port: number): string[] {
    const urls: string[] = [];
    const seen = new Set<string>();
    const addUrl = (url: string): void => {
      if (!seen.has(url)) {
        seen.add(url);
        urls.push(url);
      }
    };

    addUrl(`http://localhost:${port}`);
    if (host && !["0.0.0.0", "::", "127.0.0.1", "localhost"].includes(host)) {
      addUrl(`http://${host}:${port}`);
    }

    const ifaces = os.networkInterfaces();
    for (const list of Object.values(ifaces)) {
      for (const iface of list || []) {
        if (iface && iface.family === "IPv4" && !iface.internal) {
          addUrl(`http://${iface.address}:${port}`);
        }
      }
    }
    return urls;
  }
}
