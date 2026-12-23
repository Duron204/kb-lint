/** 类型化 API 客户端：统一请求与错误处理。 */

import type {
  ExportFormat,
  FsListResponse,
  FsRootsResponse,
  HealthResponse,
  JudgeStatus,
  RunDetail,
  RunListResponse,
  RunRequest,
  SourcePayload,
  SourceTestResult,
} from "./types";

/** 解析 FastAPI 错误体：detail 为字符串直接用，数组则拼接各条 msg。 */
function extractErrorMessage(body: unknown, status: number): string {
  const detail =
    body !== null && typeof body === "object"
      ? (body as { detail?: unknown }).detail
      : undefined;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        item !== null &&
        typeof item === "object" &&
        typeof (item as { msg?: unknown }).msg === "string"
          ? (item as { msg: string }).msg
          : "",
      )
      .filter((msg) => msg !== "");
    if (messages.length > 0) return messages.join("；");
  }
  return `请求失败（HTTP ${status}）`;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new Error(extractErrorMessage(body, response.status));
  }
  return (await response.json()) as T;
}

function sendJson<T>(
  method: "POST" | "DELETE",
  url: string,
  body?: unknown,
): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  return request<T>(url, init);
}

export function exportUrl(id: string, format: ExportFormat): string {
  return `/api/runs/${encodeURIComponent(id)}/export?format=${format}`;
}

export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health");
}

export function getJudgeStatus(): Promise<JudgeStatus> {
  return request<JudgeStatus>("/api/judge/status");
}

export function getFsRoots(): Promise<FsRootsResponse> {
  return request<FsRootsResponse>("/api/fs/roots");
}

export function listFsDir(path: string): Promise<FsListResponse> {
  return request<FsListResponse>(
    `/api/fs/list?path=${encodeURIComponent(path)}`,
  );
}

export function testSource(payload: SourcePayload): Promise<SourceTestResult> {
  return sendJson<SourceTestResult>("POST", "/api/sources/test", payload);
}

export function createRun(req: RunRequest): Promise<{ run_id: string }> {
  return sendJson<{ run_id: string }>("POST", "/api/runs", req);
}

export function getRun(id: string): Promise<RunDetail> {
  return request<RunDetail>(`/api/runs/${encodeURIComponent(id)}`);
}

export function listRuns(): Promise<RunListResponse> {
  return request<RunListResponse>("/api/runs");
}

export function deleteRun(id: string): Promise<{ deleted: boolean }> {
  return sendJson<{ deleted: boolean }>(
    "DELETE",
    `/api/runs/${encodeURIComponent(id)}`,
  );
}
