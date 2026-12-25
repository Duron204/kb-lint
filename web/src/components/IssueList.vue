<script setup lang="ts">
import { computed, ref } from "vue";

import {
  CATEGORY_LABELS,
  SEVERITY_LABELS,
  STATUS_LABELS,
  actionLabel,
  categoryLabel,
  severityLabel,
  statusLabel,
} from "../labels";
import { filterIssues } from "../lib/format";
import type { Issue } from "../types";

const props = defineProps<{ issues: Issue[]; documents?: number }>();

const category = ref("");
const severity = ref("");
const status = ref("");
const keyword = ref("");

function toOptions(labels: Record<string, string>): Array<{ value: string; label: string }> {
  return Object.entries(labels).map(([value, label]) => ({ value, label }));
}

const categoryOptions = toOptions(CATEGORY_LABELS);
const severityOptions = toOptions(SEVERITY_LABELS);
const statusOptions = toOptions(STATUS_LABELS);

function searchText(issue: Issue): string {
  return [
    issue.rule_id,
    issue.message,
    issue.suggestion,
    issue.action,
    issue.document_title ?? "",
    issue.document_id ?? "",
    ...(issue.chunk_ids ?? []),
    JSON.stringify(issue.evidence ?? {}),
  ]
    .join("\n")
    .toLowerCase();
}

const hasActiveFilters = computed(
  () =>
    category.value !== "" ||
    severity.value !== "" ||
    status.value !== "" ||
    keyword.value.trim() !== "",
);

function resetFilters(): void {
  category.value = "";
  severity.value = "";
  status.value = "";
  keyword.value = "";
}

const visible = computed(() => {
  const filtered = filterIssues(props.issues, {
    category: category.value === "" ? null : category.value,
    severity: severity.value === "" ? null : severity.value,
    status: status.value === "" ? null : status.value,
  });
  const query = keyword.value.trim().toLowerCase();
  if (query === "") return filtered;
  return filtered.filter((issue) => searchText(issue).includes(query));
});

/** 视为「有内容」：排除 null / undefined / 空字符串（0 与 false 保留）。 */
function hasValue(value: unknown): boolean {
  return value !== undefined && value !== null && value !== "";
}

function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (value === undefined || value === null) return "";
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

const EVIDENCE_LABELS: Record<string, string> = {
  ratio: "噪声比例",
  count: "数量",
  matches: "命中内容",
  line: "行内容",
  doc_count: "出现文档数",
  similarity: "相似度",
  document_ids: "文档 ID",
  missing: "缺失字段",
  position: "位置",
  table_rows: "表格行数",
  heading: "标题",
  ending: "结尾",
  length: "长度",
  threshold: "阈值",
  kind: "类型",
  fullwidth: "全角标点数",
  halfwidth: "半角标点数",
  fullwidth_ratio: "全角占比",
  halfwidth_ratio: "半角占比",
  date: "日期",
  age_days: "逾期天数",
  expires: "过期日期",
  superseded_by: "被替代为",
  status: "状态",
  review_by: "复核日期",
  effective: "生效日期",
  family: "文档系列",
  newest: "最新文档",
};

/** 已由专用区域展示或单独处理的 evidence 键。 */
const HANDLED_KEYS = new Set([
  "a",
  "b",
  "a_value",
  "b_value",
  "text",
  "judge_reason",
]);

interface EvidenceField {
  key: string;
  label: string;
  value: string;
}

interface IssueCard {
  index: number;
  issue: Issue;
  sides: {
    hasA: boolean;
    hasB: boolean;
    a: string;
    b: string;
    aValue: string;
    bValue: string;
    similarity: string;
  } | null;
  textSnippet: string;
  fields: EvidenceField[];
  judgeReason: string;
  location: string;
  chunkText: string;
}

function formatEvidenceField(key: string, value: unknown): EvidenceField {
  const label = EVIDENCE_LABELS[key] ?? key;

  if (key === "missing" && Array.isArray(value)) {
    return {
      key,
      label,
      value: value.map((item) => asText(item)).join("、"),
    };
  }

  if (key === "matches" && Array.isArray(value)) {
    const lines = value.map((item) => {
      if (
        item !== null &&
        typeof item === "object" &&
        "kind" in item &&
        "masked" in item
      ) {
        const match = item as { kind: unknown; masked: unknown };
        return `${asText(match.kind)}: ${asText(match.masked)}`;
      }
      return asText(item);
    });
    return { key, label, value: lines.join("\n") };
  }

  if (typeof value === "object" && value !== null) {
    return { key, label, value: asText(value) };
  }

  return { key, label, value: asText(value) };
}

function buildCard(issue: Issue, index: number): IssueCard {
  const evidence: Record<string, unknown> = issue.evidence ?? {};

  const hasA = hasValue(evidence.a);
  const hasB = hasValue(evidence.b);
  const sidesPresent = hasA || hasB;

  const textRaw = evidence.text;
  const textSnippet =
    !sidesPresent && typeof textRaw === "string" && textRaw !== ""
      ? textRaw
      : "";

  const judgeReason =
    typeof evidence.judge_reason === "string"
      ? evidence.judge_reason.trim()
      : "";

  const fields: EvidenceField[] = [];
  for (const [key, value] of Object.entries(evidence)) {
    if (HANDLED_KEYS.has(key)) continue;
    // similarity 已在原文 A/B 旁展示时不再重复列出。
    if (key === "similarity" && sidesPresent) continue;
    if (!hasValue(value)) continue;
    fields.push(formatEvidenceField(key, value));
  }

  const sides = sidesPresent
    ? {
        hasA,
        hasB,
        a: asText(evidence.a),
        b: asText(evidence.b),
        aValue: hasValue(evidence.a_value) ? asText(evidence.a_value) : "",
        bValue: hasValue(evidence.b_value) ? asText(evidence.b_value) : "",
        similarity: hasValue(evidence.similarity)
          ? asText(evidence.similarity)
          : "",
      }
    : null;

  const chunkIds = Array.isArray(issue.chunk_ids) ? issue.chunk_ids : [];

  return {
    index,
    issue,
    sides,
    textSnippet,
    fields,
    judgeReason,
    location: issue.document_title || issue.document_id || "未归属文档",
    chunkText: chunkIds.join(", "),
  };
}

const cards = computed<IssueCard[]>(() =>
  visible.value.map((issue, index) => buildCard(issue, index)),
);
</script>

<template>
  <div class="issue-list">
    <div class="filter-bar">
      <label class="filter-field">
        <span>类别</span>
        <select v-model="category">
          <option value="">全部</option>
          <option
            v-for="opt in categoryOptions"
            :key="opt.value"
            :value="opt.value"
          >
            {{ opt.label }}
          </option>
        </select>
      </label>

      <label class="filter-field">
        <span>严重度</span>
        <select v-model="severity">
          <option value="">全部</option>
          <option
            v-for="opt in severityOptions"
            :key="opt.value"
            :value="opt.value"
          >
            {{ opt.label }}
          </option>
        </select>
      </label>

      <label class="filter-field">
        <span>状态</span>
        <select v-model="status">
          <option value="">全部</option>
          <option
            v-for="opt in statusOptions"
            :key="opt.value"
            :value="opt.value"
          >
            {{ opt.label }}
          </option>
        </select>
      </label>

      <label class="filter-field filter-search">
        <span>搜索</span>
        <input
          v-model="keyword"
          type="search"
          placeholder="规则编号 / 问题 / 原文关键词"
        />
      </label>

      <span class="issue-count">
        显示 {{ visible.length }} / {{ issues.length }} 条
        <button
          v-if="hasActiveFilters"
          type="button"
          class="reset-btn"
          @click="resetFilters"
        >
          清空筛选
        </button>
      </span>
    </div>

    <p v-if="issues.length === 0 && documents === 0" class="empty-state">
      未发现任何文档（空知识库），请检查数据源或放入文档后重新体检。
    </p>
    <p v-else-if="issues.length === 0" class="empty-state">
      未发现问题，知识库很干净 🎉
    </p>
    <p v-else-if="visible.length === 0" class="empty-state">
      没有符合筛选条件的问题
    </p>

    <div v-else class="issue-cards">
      <article
        v-for="card in cards"
        :key="card.issue.id || card.index"
        class="issue-card"
        :data-category="card.issue.category"
        :data-severity="card.issue.severity"
        :data-status="card.issue.status"
      >
        <header class="issue-head">
          <code class="rule-id">{{ card.issue.rule_id }}</code>
          <span class="badge" :class="`sev-${card.issue.severity}`">
            {{ severityLabel(card.issue.severity) }}
          </span>
          <span class="badge" :class="`status-${card.issue.status}`">
            {{ statusLabel(card.issue.status) }}
          </span>
          <span class="issue-category">
            {{ categoryLabel(card.issue.category) }}
          </span>
        </header>

        <p class="issue-message">{{ card.issue.message }}</p>

        <section
          v-if="
            card.sides ||
            card.textSnippet ||
            card.fields.length > 0 ||
            card.judgeReason
          "
          class="issue-evidence"
        >
          <template v-if="card.sides">
            <p v-if="card.sides.similarity" class="evidence-meta">
              相似度：{{ card.sides.similarity }}
            </p>
            <div class="evidence-sides">
              <div v-if="card.sides.hasA" class="evidence-side">
                <p class="evidence-title">原文 A</p>
                <blockquote class="evidence-quote">
                  {{ card.sides.a }}
                </blockquote>
                <p v-if="card.sides.aValue" class="evidence-annotation">
                  值：{{ card.sides.aValue }}
                </p>
              </div>
              <div v-if="card.sides.hasB" class="evidence-side">
                <p class="evidence-title">原文 B</p>
                <blockquote class="evidence-quote">
                  {{ card.sides.b }}
                </blockquote>
                <p v-if="card.sides.bValue" class="evidence-annotation">
                  值：{{ card.sides.bValue }}
                </p>
              </div>
            </div>
          </template>

          <template v-else-if="card.textSnippet">
            <p class="evidence-title">原文片段</p>
            <blockquote class="evidence-quote">
              {{ card.textSnippet }}
            </blockquote>
          </template>

          <dl v-if="card.fields.length > 0" class="evidence-fields">
            <template v-for="field in card.fields" :key="field.key">
              <dt>{{ field.label }}</dt>
              <dd>{{ field.value }}</dd>
            </template>
          </dl>

          <p v-if="card.judgeReason" class="judge-reason">
            判官理由：{{ card.judgeReason }}
          </p>
        </section>

        <p v-if="card.issue.suggestion" class="issue-suggestion">
          建议：{{ card.issue.suggestion }}
        </p>

        <footer class="issue-foot">
          <p class="issue-location">
            <span>{{ card.location }}</span>
            <code v-if="card.chunkText" class="chunk-ids">
              {{ card.chunkText }}
            </code>
          </p>
          <span v-if="card.issue.action" class="issue-action">
            动作：{{ actionLabel(card.issue.action) }}
          </span>
        </footer>
      </article>
    </div>
  </div>
</template>

<style scoped>
.issue-list {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px 16px;
  padding: 12px 16px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
}

.filter-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--color-text-muted);
}

.filter-field select,
.filter-field input {
  min-width: 112px;
  font: inherit;
  color: var(--color-text);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 5px 10px;
}

.filter-search input {
  min-width: 220px;
}

.filter-field select:focus,
.filter-field input:focus {
  outline: 2px solid color-mix(in srgb, var(--color-primary) 35%, transparent);
  outline-offset: -1px;
  border-color: var(--color-primary);
}

.issue-count {
  margin-left: auto;
  align-self: center;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--color-text-muted);
}

.reset-btn {
  border: none;
  background: none;
  padding: 0;
  font: inherit;
  font-size: 12px;
  color: var(--color-primary);
  cursor: pointer;
}

.reset-btn:hover {
  text-decoration: underline;
}

.empty-state {
  margin: 0;
  padding: 32px 16px;
  text-align: center;
  color: var(--color-text-muted);
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius);
}

.issue-cards {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.issue-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px 18px;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-left: 4px solid var(--color-border);
  border-radius: var(--radius);
}

.issue-card[data-severity="critical"] {
  border-left-color: var(--color-danger);
}

.issue-card[data-severity="major"] {
  border-left-color: var(--color-warning);
}

.issue-card[data-severity="minor"] {
  border-left-color: var(--color-primary);
}

.issue-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.rule-id {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: var(--color-text-muted);
  background: var(--color-bg);
  border-radius: 4px;
  padding: 2px 6px;
}

.badge {
  font-size: 12px;
  font-weight: 600;
  line-height: 1.6;
  border-radius: 999px;
  padding: 1px 8px;
}

.sev-critical {
  color: var(--color-danger);
  background: color-mix(in srgb, var(--color-danger) 10%, transparent);
}

.sev-major {
  color: var(--color-warning);
  background: color-mix(in srgb, var(--color-warning) 14%, transparent);
}

.sev-minor {
  color: var(--color-primary);
  background: color-mix(in srgb, var(--color-primary) 10%, transparent);
}

.status-confirmed {
  color: var(--color-success);
  background: color-mix(in srgb, var(--color-success) 10%, transparent);
}

.status-unverified {
  color: var(--color-warning);
  background: color-mix(in srgb, var(--color-warning) 14%, transparent);
}

.status-dismissed {
  color: var(--color-text-muted);
  background: var(--color-bg);
}

.issue-category {
  margin-left: auto;
  font-size: 13px;
  color: var(--color-text-muted);
}

.issue-message {
  margin: 0;
  font-size: 15px;
  font-weight: 500;
  color: var(--color-text);
  word-break: break-word;
}

.issue-evidence {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.evidence-sides {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 10px;
}

.evidence-side {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.evidence-title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text-muted);
}

.evidence-quote {
  margin: 0;
  padding: 8px 10px;
  font-size: 13px;
  color: var(--color-text);
  background: var(--color-bg);
  border-left: 3px solid var(--color-border);
  border-radius: 0 6px 6px 0;
  white-space: pre-wrap;
  word-break: break-word;
}

.evidence-meta,
.evidence-annotation {
  margin: 0;
  font-size: 12px;
  color: var(--color-text-muted);
}

.evidence-fields {
  margin: 0;
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 4px 12px;
  padding: 8px 10px;
  font-size: 13px;
  background: var(--color-bg);
  border-radius: 6px;
}

.evidence-fields dt {
  color: var(--color-text-muted);
}

.evidence-fields dd {
  margin: 0;
  color: var(--color-text);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12.5px;
  white-space: pre-wrap;
  word-break: break-word;
}

.judge-reason {
  margin: 0;
  padding: 6px 10px;
  font-size: 13px;
  color: var(--color-text);
  background: color-mix(in srgb, var(--color-primary) 5%, var(--color-bg));
  border-radius: 6px;
  word-break: break-word;
}

.issue-suggestion {
  margin: 0;
  font-size: 13px;
  color: var(--color-text);
  word-break: break-word;
}

.issue-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  padding-top: 8px;
  border-top: 1px dashed var(--color-border);
  font-size: 13px;
}

.issue-location {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  color: var(--color-text-muted);
}

.chunk-ids {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  color: var(--color-text-muted);
}

.issue-action {
  margin-left: auto;
  font-size: 13px;
  font-weight: 500;
  color: var(--color-primary);
}
</style>
