/** 面向用户的中文标签映射；未知值原样返回。 */

export const CATEGORY_LABELS: Record<string, string> = {
  duplicate: "重复",
  stale: "过期",
  chunking: "切块断裂",
  noise: "编码噪声",
  metadata: "缺失元数据",
  sensitive: "敏感信息",
  conflict: "矛盾候选",
};

export const SEVERITY_LABELS: Record<string, string> = {
  critical: "严重",
  major: "主要",
  minor: "轻微",
};

export const STATUS_LABELS: Record<string, string> = {
  confirmed: "已确认",
  unverified: "待复核",
};

export const ACTION_LABELS: Record<string, string> = {
  delete: "删除",
  "re-chunk": "重切",
  "re-ingest": "重新入库",
  review: "人工复核",
  "re-embed": "重新嵌入",
};

export function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category] ?? category;
}

export function severityLabel(severity: string): string {
  return SEVERITY_LABELS[severity] ?? severity;
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action;
}
