/** 纯函数工具：问题筛选、修复队列 Markdown 解析、分数格式化、路径拼接。 */

import type { Issue } from "../types";

export interface IssueFilter {
  category: string | null;
  severity: string | null;
  status: string | null;
}

/** null 表示不过滤；三个条件同时满足才保留。 */
export function filterIssues(issues: Issue[], f: IssueFilter): Issue[] {
  return issues.filter(
    (issue) =>
      (f.category === null || issue.category === f.category) &&
      (f.severity === null || issue.severity === f.severity) &&
      (f.status === null || issue.status === f.status),
  );
}

export interface FixQueueItem {
  action: string;
  id: string;
  message: string;
}

export interface FixQueueGroup {
  title: string;
  items: FixQueueItem[];
}

const GROUP_RE = /^##\s+(.+?)\s*$/;
const ITEM_RE = /^-\s+\[([^\]]+)\]\s+#(\S+)(?:\s+(.*))?$/;

/**
 * 解析 `fix-queue.md`：跳过 `# ` 标题行与 `> ` 摘要行；
 * `## <title>` 开新组；`- [<action>] #<id> [<message>]` 解析为条目，
 * message 原样保留，缺省为空字符串。
 */
export function parseFixQueue(md: string): FixQueueGroup[] {
  const groups: FixQueueGroup[] = [];
  let current: FixQueueGroup | null = null;

  for (const rawLine of md.split(/\r?\n/)) {
    const line = rawLine.trimEnd();
    if (line.trim() === "") continue;

    const groupMatch = GROUP_RE.exec(line);
    if (groupMatch) {
      current = { title: groupMatch[1].trim(), items: [] };
      groups.push(current);
      continue;
    }

    const itemMatch = ITEM_RE.exec(line);
    if (itemMatch && current) {
      current.items.push({
        action: itemMatch[1],
        id: itemMatch[2],
        message: itemMatch[3] ?? "",
      });
    }
  }

  return groups;
}

/** null/undefined → "—"，否则 `${score}`。 */
export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined) return "—";
  return `${score}`;
}

function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

/** 解析 ISO 时间；没有时区后缀的值按 UTC 处理（容器与报告统一写 UTC）。 */
function parseIso(iso: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`);
}

/** ISO 时间 → 本地 `YYYY-MM-DD HH:mm`；无法解析时原样返回。 */
export function formatDateTime(iso: string): string {
  const date = parseIso(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** ISO 时间 → 本地 `MM-DD HH:mm`；无法解析时原样返回。 */
export function formatShortDateTime(iso: string): string {
  const date = parseIso(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return `${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/** 去掉 rootPath 末尾分隔符与 relative 开头的 "./"，用 "/" 连接；盘符根（如 C:\）保留原样。 */
export function joinFsPath(rootPath: string, relative: string): string {
  const rel = relative.replace(/^(?:\.\/)+/, "");
  const isDriveRoot = /^[A-Za-z]:[\\/]$/.test(rootPath);
  if (rel === "" || rel === ".") {
    if (isDriveRoot) return rootPath;
    return rootPath.replace(/[\\/]+$/, "") || rootPath;
  }
  if (isDriveRoot) return `${rootPath.slice(0, 2)}/${rel}`;
  const root = rootPath.replace(/[\\/]+$/, "");
  return `${root}/${rel}`;
}
