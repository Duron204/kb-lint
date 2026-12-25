/** 与 src/kblint/models.py、schemas.py、store.py 对齐的 API 数据类型。 */

export type Category =
  | "duplicate"
  | "stale"
  | "chunking"
  | "noise"
  | "metadata"
  | "sensitive"
  | "conflict";

export type Severity = "critical" | "major" | "minor";

export type Status = "confirmed" | "unverified" | "dismissed";

export interface Issue {
  id: string;
  rule_id: string;
  category: Category;
  severity: Severity;
  status: Status;
  message: string;
  suggestion: string;
  action: string;
  chunk_ids: string[];
  document_id: string | null;
  document_title: string | null;
  evidence: Record<string, unknown>;
}

export interface JudgeMeta {
  enabled: boolean;
  model: string | null;
  prompt_version: string;
  pairs_judged: number;
  pairs_failed: number;
  pairs_unreviewed: number;
  stale_judged?: number;
  stale_failed?: number;
  duration_s: number;
  cache_hits: number;
}

export interface RunStats {
  documents: number;
  chunks: number;
  confirmed: number;
  unverified: number;
  counts_by_severity: Record<string, number>;
  counts_by_category: Record<string, number>;
  candidate_pairs_total: number;
  candidate_pairs_listed: number;
  candidate_pairs_truncated: number;
}

export interface Report {
  schema_version: string;
  tool_version: string;
  source_label: string;
  created_at: string;
  score: number;
  confirmed_penalty: number;
  unverified_penalty: number;
  category_scores: Record<string, number>;
  issues: Issue[];
  stats: RunStats;
  judge_meta: JudgeMeta;
  gate_passed?: boolean | null;
  gate_reasons?: string[];
}

export type RunStatus = "running" | "done" | "failed";

/** 运行记录索引（`GET /api/runs` 的单条摘要，不含 progress）。 */
export interface RunSummary {
  id: string;
  created_at: string;
  finished_at: string | null;
  status: RunStatus;
  source_label: string;
  judge_model: string | null;
  score: number | null;
  confirmed: number | null;
  unverified: number | null;
  gate_passed: boolean | null;
  gate_reasons: string[];
  error: string | null;
}

/** `GET /api/runs/{id}` 的响应：摘要 + progress + 报告正文。 */
export interface RunDetail extends RunSummary {
  progress: string[];
  report: Report | null;
}

export interface RunListResponse {
  runs: RunSummary[];
}

export type SourceType = "files" | "dify" | "qdrant";

/** `POST /api/sources/test` 与 `POST /api/runs` 的源配置请求体（服务端 extra=forbid）。 */
export interface SourcePayload {
  type: SourceType;
  path?: string;
  base_url?: string | null;
  dataset_id?: string | null;
  api_key?: string | null;
  url?: string | null;
  collection?: string | null;
  text_field?: string;
  field_map?: Record<string, string[]>;
  required_metadata?: string[];
}

export interface JudgePayload {
  model: string;
  base_url?: string | null;
}

export type FailOn = "critical" | "major" | "minor" | "never";

export interface ThresholdsPayload {
  fail_under: number | null;
  fail_on: FailOn;
  fail_on_unverified: boolean;
  fail_on_empty: boolean;
}

export interface RunRequest {
  source: SourcePayload;
  judge?: JudgePayload | null;
  thresholds?: ThresholdsPayload;
  max_candidates?: number;
  judge_max_pairs?: number;
}

export interface JudgeStatus {
  available: boolean;
  base_url: string;
  models: string[];
  error: string | null;
}

export interface FsRoot {
  path: string;
  name: string;
  dirs: string[];
  exists: boolean;
  readable: boolean;
  error: string | null;
}

export interface FsRootsResponse {
  separator: string;
  roots: FsRoot[];
}

export interface FsListResponse {
  path: string;
  parent: string | null;
  dirs: string[];
}

export type SourceTestResult =
  | { ok: true; label: string; documents: number; chunks: number }
  | { ok: false; error: string };

export interface HealthResponse {
  status: string;
  version: string;
}

export type ExportFormat = "html" | "json" | "md";
