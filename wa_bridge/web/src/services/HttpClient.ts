import axios, { type AxiosError, type AxiosInstance } from "axios";

export class HttpClient {
  private readonly client: AxiosInstance;
  private readonly onUnauthorized: () => void;

  constructor(onUnauthorized: () => void) {
    this.onUnauthorized = onUnauthorized;
    this.client = axios.create({
      withCredentials: true,
      timeout: 60000,
      headers: {
        "Content-Type": "application/json",
      },
    });

    this.client.interceptors.response.use(
      (response) => response,
      (error: AxiosError<{ error?: string }>) => {
        if (error.response?.status === 401) {
          this.onUnauthorized();
          return Promise.reject(new Error("Sesión expirada"));
        }
        const backendError = error.response?.data?.error;
        if (backendError) {
          return Promise.reject(new Error(backendError));
        }
        if (error.response) {
          return Promise.reject(new Error(`Error HTTP ${error.response.status}`));
        }
        return Promise.reject(new Error(error.message || "Error de conexión"));
      }
    );
  }

  async get<T>(url: string, params?: Record<string, string | number | undefined>): Promise<T> {
    const res = await this.client.get<T>(url, { params });
    return res.data;
  }

  async post<T>(url: string, data?: unknown): Promise<T> {
    const res = await this.client.post<T>(url, data ?? {});
    return res.data;
  }

  async put<T>(url: string, data?: unknown): Promise<T> {
    const res = await this.client.put<T>(url, data ?? {});
    return res.data;
  }

  async delete<T>(url: string, params?: Record<string, string | number | undefined>): Promise<T> {
    const res = await this.client.delete<T>(url, { params });
    return res.data;
  }

  async downloadBlob(url: string, body: unknown, fallbackFilename: string): Promise<{ blob: Blob; filename: string }> {
    const res = await this.client.post<Blob>(url, body, { responseType: "blob" });
    const cd = String(res.headers["content-disposition"] || "");
    const match = /filename="?([^";\r\n]+)"?/i.exec(cd);
    const filename = match ? match[1] : fallbackFilename;
    return { blob: res.data, filename };
  }
}
