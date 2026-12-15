/** 统一后端 API 客户端：自动适配浏览器开发模式、FastAPI 单端口托管与 Electron 桌面端动态端口。 */

let resolvedBaseUrl = "";

export async function initBackendUrl(): Promise<string> {
  if (window.mathmodelDesktop?.getBackendUrl) {
    resolvedBaseUrl = await window.mathmodelDesktop.getBackendUrl();
    return resolvedBaseUrl;
  }
  const envUrl = import.meta.env.VITE_API_URL as string | undefined;
  resolvedBaseUrl = envUrl ? envUrl.replace(/\/$/, "") : "";
  return resolvedBaseUrl;
}

export function getBackendBaseUrl(): string {
  return resolvedBaseUrl;
}

export function buildApiUrl(path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `${resolvedBaseUrl}${clean}`;
}

export function encodeRelPath(relPath: string): string {
  return relPath
    .trim()
    .replace(/^\.\//, "")
    .split("/")
    .map((seg) => encodeURIComponent(seg))
    .join("/");
}

export function buildWsUrl(path: string): string {
  const clean = path.startsWith("/") ? path : `/${path}`;
  if (resolvedBaseUrl) {
    const wsBase = resolvedBaseUrl.replace(/^http/, "ws");
    return `${wsBase}${clean}`;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${clean}`;
}

export async function apiRequest<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const res = await fetch(buildApiUrl(path), options);
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`;
    try {
      const errData = await res.json();
      if (Array.isArray(errData?.detail)) {
        detail = errData.detail
          .map((item: any) => item?.msg || JSON.stringify(item))
          .join("；");
      } else if (typeof errData?.detail === "string" && errData.detail.trim()) {
        detail = errData.detail;
      } else if (errData?.detail) {
        detail = JSON.stringify(errData.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}
