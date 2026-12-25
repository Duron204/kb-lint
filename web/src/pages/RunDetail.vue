<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";

import { deleteRun, exportUrl, getRun } from "../api";
import IssueList from "../components/IssueList.vue";
import {
  actionLabel,
  categoryLabel,
} from "../labels";
import {
  formatDateTime,
  formatScore,
  parseFixQueue,
  type FixQueueGroup,
} from "../lib/format";
import type { Category, RunDetail } from "../types";

const route = useRoute();
const router = useRouter();

const runId = computed(() => {
  const raw = route.params.id;
  if (typeof raw === "string") return raw;
  if (Array.isArray(raw)) return raw[0] ?? "";
  return "";
});

const info = ref<RunDetail | null>(null);
const loading = ref(true);
const loadError = ref("");
const deleting = ref(false);
const deleteError = ref("");

const fixQueueGroups = ref<FixQueueGroup[]>([]);
const fixQueueLoading = ref(false);
const fixQueueError = ref("");

let pollTimer: ReturnType<typeof setInterval> | null = null;
let pollInFlightId: string | null = null;
let fixQueueToken = 0;
let fixQueueAttemptedFor: string | null = null;

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function formatPenalty(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function stopPolling(): void {
  if (pollTimer !== null) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function resetForRun(): void {
  stopPolling();
  pollInFlightId = null;
  fixQueueToken += 1;
  fixQueueAttemptedFor = null;
  info.value = null;
  loading.value = true;
  loadError.value = "";
  deleteError.value = "";
  deleting.value = false;
  fixQueueGroups.value = [];
  fixQueueLoading.value = false;
  fixQueueError.value = "";
}

async function loadFixQueue(id: string): Promise<void> {
  const token = ++fixQueueToken;
  fixQueueLoading.value = true;
  fixQueueError.value = "";
  try {
    const response = await fetch(exportUrl(id, "md"));
    if (token !== fixQueueToken) return;
    if (!response.ok) {
      fixQueueGroups.value = [];
      fixQueueError.value = `加载修复队列失败（HTTP ${response.status}）`;
      return;
    }
    const markdown = await response.text();
    if (token !== fixQueueToken) return;
    fixQueueGroups.value = parseFixQueue(markdown);
  } catch (err) {
    if (token !== fixQueueToken) return;
    fixQueueGroups.value = [];
    fixQueueError.value = `无法加载修复队列：${errorMessage(err)}`;
  } finally {
    if (token === fixQueueToken) {
      fixQueueLoading.value = false;
    }
  }
}

function retryFixQueue(): void {
  const id = runId.value;
  if (!id) return;
  fixQueueAttemptedFor = id;
  void loadFixQueue(id);
}

function applyRecord(record: RunDetail, id: string): void {
  info.value = record;
  loadError.value = "";
  loading.value = false;
  if (record.status === "running") {
    startPolling(id);
    return;
  }
  stopPolling();
  if (record.report !== null && fixQueueAttemptedFor !== id) {
    fixQueueAttemptedFor = id;
    void loadFixQueue(id);
  }
}

async function poll(id: string): Promise<void> {
  if (pollInFlightId === id) return;
  pollInFlightId = id;
  try {
    const record = await getRun(id);
    if (runId.value !== id) return;
    applyRecord(record, id);
  } catch (err) {
    if (runId.value !== id) return;
    // 轮询失败不清空已有数据，显示错误条，下一个 tick 继续重试。
    loadError.value = errorMessage(err);
  } finally {
    if (pollInFlightId === id) pollInFlightId = null;
  }
}

function startPolling(id: string): void {
  if (pollTimer !== null) return;
  pollTimer = setInterval(() => {
    void poll(id);
  }, 1000);
}

async function loadFor(id: string): Promise<void> {
  try {
    const record = await getRun(id);
    if (runId.value !== id) return;
    applyRecord(record, id);
  } catch (err) {
    if (runId.value !== id) return;
    loadError.value = errorMessage(err);
  } finally {
    if (runId.value === id) loading.value = false;
  }
}

function retryLoad(): void {
  const id = runId.value;
  if (!id) return;
  loading.value = true;
  loadError.value = "";
  void loadFor(id);
}

watch(
  runId,
  (id) => {
    resetForRun();
    if (id) {
      void loadFor(id);
    } else {
      loading.value = false;
      loadError.value = "缺少运行记录 ID";
    }
  },
  { immediate: true },
);

onUnmounted(() => {
  stopPolling();
  fixQueueToken += 1;
});

const report = computed(() => info.value?.report ?? null);

const isRunning = computed(() => info.value?.status === "running");

const CATEGORY_ORDER: readonly Category[] = [
  "duplicate",
  "stale",
  "chunking",
  "noise",
  "metadata",
  "sensitive",
  "conflict",
];

const categoryRows = computed(() => {
  const current = report.value;
  if (!current) return [];
  return CATEGORY_ORDER.map((category) => {
    const raw = current.category_scores?.[category];
    const score = typeof raw === "number" ? raw : null;
    return {
      category,
      label: categoryLabel(category),
      scoreText: score === null ? "—" : `${score}`,
      width:
        score === null
          ? "0%"
          : `${Math.max(0, Math.min(100, score))}%`,
    };
  });
});

const severityCounts = computed(() => {
  const current = report.value;
  const confirmed = { critical: 0, major: 0, minor: 0 };
  if (!current) {
    return { ...confirmed, confirmedTotal: 0, unverified: 0 };
  }
  for (const issue of current.issues) {
    if (issue.status === "confirmed") confirmed[issue.severity] += 1;
  }
  return {
    ...confirmed,
    confirmedTotal: current.stats?.confirmed ?? 0,
    unverified: current.stats?.unverified ?? 0,
  };
});

const gateBadge = computed<{ passed: boolean; text: string } | null>(() => {
  const passed = info.value?.gate_passed;
  if (passed === true) return { passed: true, text: "门禁：通过" };
  if (passed === false) return { passed: false, text: "门禁：未通过" };
  return null;
});

const gateReasons = computed<string[]>(() => info.value?.gate_reasons ?? []);

const judgeAllFailedReport = computed(
  () => info.value?.status === "failed" && report.value !== null,
);

const judgeInfo = computed<string>(() => {
  const current = report.value;
  if (!current) return "";
  const jm = current.judge_meta;
  if (!jm.enabled) {
    return `判官：未启用（确定性模式），${current.stats.unverified} 个矛盾候选待人工复核`;
  }
  const duration =
    typeof jm.duration_s === "number" ? jm.duration_s.toFixed(1) : "0.0";
  return `判官：模型 ${jm.model ?? "—"}，复核 ${jm.pairs_judged} 对，失败 ${jm.pairs_failed} 对，未复核 ${jm.pairs_unreviewed} 对，缓存命中 ${jm.cache_hits} 次，耗时 ${duration}s`;
});

const fixQueueDisplayGroups = computed(() =>
  fixQueueGroups.value.filter((group) => group.items.length > 0),
);

async function handleDelete(): Promise<void> {
  if (!window.confirm("删除后将无法恢复，确定删除这次体检记录吗？")) return;
  const id = runId.value;
  deleting.value = true;
  deleteError.value = "";
  try {
    await deleteRun(id);
    stopPolling();
    fixQueueToken += 1;
    await router.push("/history");
  } catch (err) {
    deleteError.value = errorMessage(err);
  } finally {
    deleting.value = false;
  }
}
</script>

<template>
  <section class="page run-detail">
    <p class="back-link">
      <span aria-hidden="true">←</span>
      <RouterLink to="/history">返回历史记录</RouterLink>
    </p>

    <div v-if="loadError" class="error-bar" role="alert">
      <span>✗ {{ loadError }}</span>
      <button
        v-if="!info"
        type="button"
        class="btn-secondary"
        @click="retryLoad"
      >
        重试
      </button>
    </div>

    <p v-if="loading && !info" class="hint">正在加载…</p>

    <template v-if="info">
      <div v-if="info.status === 'failed'" class="error-box" role="alert">
        体检失败：{{ info.error }}
      </div>
      <div
        v-if="info.status === 'failed' && report"
        class="info-bar warning-bar"
        role="status"
      >
        判官调用全部失败，判官模式未生效
      </div>

      <!-- 运行中视图 -->
      <section v-if="isRunning" class="panel running-view">
        <h1>正在体检…</h1>
        <p class="running-source">数据源：{{ info.source_label }}</p>
        <ol v-if="info.progress.length > 0" class="progress-list">
          <li
            v-for="(step, index) in info.progress"
            :key="index"
            class="progress-step"
            :class="{ current: index === info.progress.length - 1 }"
          >
            <span class="progress-dot" aria-hidden="true"></span>
            <span class="progress-text">{{ step }}</span>
            <span
              v-if="index === info.progress.length - 1"
              class="progress-badge"
            >
              进行中
            </span>
          </li>
        </ol>
        <p v-else class="hint">等待任务开始…</p>
        <p class="running-note">
          可离开此页，稍后在<RouterLink to="/history">历史记录</RouterLink>查看
        </p>
      </section>

      <!-- 报告视图（done，或 failed 但仍有报告） -->
      <template v-else-if="report">
        <h1>体检报告</h1>

        <section class="panel report-header">
          <div class="score-block">
            <span class="score-number">{{ formatScore(report.score) }}</span>
            <span class="score-total">/100</span>
            <span v-if="judgeAllFailedReport" class="score-tentative">
              暂定
            </span>
          </div>
          <div class="report-meta">
            <p class="report-source">{{ report.source_label }}</p>
            <p class="report-time">{{ formatDateTime(report.created_at) }}</p>
            <p class="report-volume">
              文档 {{ report.stats.documents }} 篇 · 区块
              {{ report.stats.chunks }} 块
            </p>
          </div>
          <span
            v-if="gateBadge"
            class="gate-badge"
            :class="gateBadge.passed ? 'gate-pass' : 'gate-fail'"
            :title="gateReasons.join('；')"
          >
            {{ gateBadge.text }}
          </span>
        </section>

        <section
          v-if="gateReasons.length > 0"
          class="panel gate-reasons"
          role="status"
        >
          <h2>门禁未通过原因</h2>
          <ul>
            <li v-for="(reason, index) in gateReasons" :key="index">
              {{ reason }}
            </li>
          </ul>
        </section>

        <section class="panel">
          <h2>分类得分</h2>
          <div class="category-scores">
            <div
              v-for="row in categoryRows"
              :key="row.category"
              class="category-row"
            >
              <div class="category-row-head">
                <span class="category-name">{{ row.label }}</span>
                <span class="category-score">{{ row.scoreText }}</span>
              </div>
              <div class="bar-track">
                <div class="bar-fill" :style="{ width: row.width }"></div>
              </div>
            </div>
          </div>
          <p class="hint category-note">
            分类得分只计已确认问题；待复核问题另扣
            {{ formatPenalty(report.unverified_penalty) }} 分，不计入分类得分。
          </p>
        </section>

        <section class="panel">
          <h2>问题统计</h2>
          <p class="stat-summary">
            已确认 {{ severityCounts.confirmedTotal }} 个（扣
            {{ formatPenalty(report.confirmed_penalty) }} 分）· 待复核
            {{ severityCounts.unverified }} 个（轻扣
            {{ formatPenalty(report.unverified_penalty) }} 分；是否参与门禁由阈值决定）
          </p>
          <div class="severity-stats">
            <div class="stat stat-critical">
              <span class="stat-label">严重（已确认）</span>
              <span class="stat-value">{{ severityCounts.critical }}</span>
            </div>
            <div class="stat stat-major">
              <span class="stat-label">主要（已确认）</span>
              <span class="stat-value">{{ severityCounts.major }}</span>
            </div>
            <div class="stat stat-minor">
              <span class="stat-label">轻微（已确认）</span>
              <span class="stat-value">{{ severityCounts.minor }}</span>
            </div>
            <div class="stat stat-unverified">
              <span class="stat-label">待复核</span>
              <span class="stat-value">{{ severityCounts.unverified }}</span>
            </div>
          </div>
          <p class="judge-info">{{ judgeInfo }}</p>
          <div
            v-if="report.stats.candidate_pairs_truncated > 0"
            class="info-bar warning-bar"
            role="status"
          >
            另有 {{ report.stats.candidate_pairs_truncated }} 对候选超出上限未列出
          </div>
        </section>

        <section class="report-section">
          <h2>问题列表</h2>
          <IssueList
            :issues="report.issues"
            :documents="report.stats.documents"
          />
        </section>

        <section class="panel report-section">
          <h2>修复队列</h2>
          <p v-if="fixQueueLoading" class="hint">正在加载修复队列…</p>
          <div v-else-if="fixQueueError" class="error-bar" role="alert">
            <span>✗ {{ fixQueueError }}</span>
            <button type="button" class="btn-secondary" @click="retryFixQueue">
              重试
            </button>
          </div>
          <p v-else-if="fixQueueDisplayGroups.length === 0" class="hint">
            修复队列为空
          </p>
          <div v-else class="fix-queue">
            <div
              v-for="(group, groupIndex) in fixQueueDisplayGroups"
              :key="groupIndex"
              class="fix-group"
            >
              <h3>{{ group.title }}</h3>
              <ul class="fix-items">
                <li
                  v-for="(item, itemIndex) in group.items"
                  :key="itemIndex"
                  class="fix-item"
                >
                  [{{ actionLabel(item.action) }}] #{{ item.id }}
                  {{ item.message }}
                </li>
              </ul>
            </div>
          </div>
        </section>

        <div class="report-actions">
          <div class="export-links">
            <a :href="exportUrl(runId, 'html')" class="btn-secondary" download>
              导出 HTML
            </a>
            <a :href="exportUrl(runId, 'json')" class="btn-secondary" download>
              导出 JSON
            </a>
            <a :href="exportUrl(runId, 'md')" class="btn-secondary" download>
              导出 Markdown
            </a>
            <RouterLink to="/" class="btn-secondary">新建体检</RouterLink>
          </div>
          <button
            type="button"
            class="btn-danger"
            :disabled="deleting"
            @click="handleDelete"
          >
            {{ deleting ? "正在删除…" : "删除本次记录" }}
          </button>
        </div>
        <div v-if="deleteError" class="error-bar" role="alert">
          ✗ {{ deleteError }}
        </div>
      </template>

      <!-- 失败且无报告 -->
      <div v-else-if="info.status === 'failed'" class="failed-links">
        <RouterLink to="/" class="btn-secondary">返回新建</RouterLink>
        <RouterLink to="/history" class="btn-secondary">查看历史</RouterLink>
      </div>

      <p v-else class="hint">暂无报告数据</p>
    </template>
  </section>
</template>

<style scoped>
.run-detail {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.run-detail h1 {
  margin: 0;
}

.run-detail h2 {
  margin: 0 0 12px;
  font-size: 16px;
}

.run-detail h3 {
  margin: 0 0 6px;
  font-size: 14px;
}

.back-link {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--color-text-muted);
}

.hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 13px;
}

.panel {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  padding: 18px 22px;
}

.report-section {
  display: flex;
  flex-direction: column;
}

.error-box {
  border: 1px solid color-mix(in srgb, var(--color-danger) 45%, transparent);
  background: color-mix(in srgb, var(--color-danger) 10%, var(--color-surface));
  color: var(--color-danger);
  border-radius: var(--radius);
  padding: 12px 16px;
  font-weight: 600;
  word-break: break-word;
}

.error-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border: 1px solid color-mix(in srgb, var(--color-danger) 35%, transparent);
  background: color-mix(in srgb, var(--color-danger) 8%, var(--color-surface));
  color: var(--color-danger);
  border-radius: 6px;
  padding: 10px 12px;
  word-break: break-word;
}

.info-bar {
  border-radius: 6px;
  padding: 10px 12px;
  font-size: 13px;
  word-break: break-word;
}

.warning-bar {
  border: 1px solid color-mix(in srgb, var(--color-warning) 40%, transparent);
  background: color-mix(in srgb, var(--color-warning) 10%, var(--color-surface));
  color: var(--color-warning);
}

.btn-secondary {
  display: inline-block;
  font: inherit;
  font-weight: 500;
  border-radius: 6px;
  padding: 6px 14px;
  cursor: pointer;
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text);
  white-space: nowrap;
  text-decoration: none;
}

.btn-secondary:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  text-decoration: none;
}

.btn-danger {
  font: inherit;
  font-weight: 500;
  border-radius: 6px;
  padding: 6px 14px;
  cursor: pointer;
  border: 1px solid color-mix(in srgb, var(--color-danger) 45%, transparent);
  background: var(--color-surface);
  color: var(--color-danger);
}

.btn-danger:hover:not(:disabled) {
  background: color-mix(in srgb, var(--color-danger) 8%, var(--color-surface));
}

.btn-danger:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* 运行中 */
.running-view {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.running-view h1 {
  font-size: 20px;
}

.running-source {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 13px;
  word-break: break-word;
}

.progress-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.progress-step {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 6px;
  color: var(--color-text-muted);
}

.progress-step.current {
  background: color-mix(in srgb, var(--color-primary) 8%, var(--color-surface));
  color: var(--color-text);
  font-weight: 600;
}

.progress-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-success);
  flex: none;
}

.progress-step.current .progress-dot {
  background: var(--color-primary);
}

.progress-badge {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-primary);
  background: color-mix(in srgb, var(--color-primary) 12%, transparent);
  border-radius: 999px;
  padding: 1px 8px;
}

.running-note {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-muted);
}

/* 报告头部 */
.report-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 16px 24px;
}

.score-block {
  display: flex;
  align-items: baseline;
  gap: 4px;
}

.score-number {
  font-size: 48px;
  font-weight: 700;
  line-height: 1;
  color: var(--color-text);
}

.score-total {
  font-size: 16px;
  color: var(--color-text-muted);
}

.score-tentative {
  margin-left: 6px;
  align-self: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-warning);
  background: color-mix(in srgb, var(--color-warning) 12%, transparent);
  border-radius: 999px;
  padding: 2px 8px;
}

.report-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.report-source {
  margin: 0;
  font-weight: 600;
  color: var(--color-text);
  word-break: break-word;
}

.report-time,
.report-volume {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-muted);
}

.gate-badge {
  margin-left: auto;
  font-weight: 600;
  font-size: 13px;
  border-radius: 999px;
  padding: 4px 12px;
}

.gate-pass {
  color: var(--color-success);
  background: color-mix(in srgb, var(--color-success) 12%, transparent);
}

.gate-fail {
  color: var(--color-danger);
  background: color-mix(in srgb, var(--color-danger) 12%, transparent);
}

.gate-reasons {
  border-color: color-mix(in srgb, var(--color-danger) 35%, var(--color-border));
}

.gate-reasons h2 {
  color: var(--color-danger);
}

.gate-reasons ul {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--color-text);
}

.category-note {
  margin-top: 12px;
}

.stat-summary {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--color-text-muted);
}

/* 分类得分 */
.category-scores {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px 20px;
}

.category-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.category-row-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-size: 13px;
}

.category-name {
  color: var(--color-text);
}

.category-score {
  font-weight: 600;
  color: var(--color-text);
}

.bar-track {
  height: 6px;
  border-radius: 999px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  overflow: hidden;
}

.bar-fill {
  height: 100%;
  background: var(--color-primary);
  border-radius: 999px;
}

/* 统计 */
.severity-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
}

.stat-label {
  font-size: 12px;
  color: var(--color-text-muted);
}

.stat-value {
  font-size: 20px;
  font-weight: 700;
  color: var(--color-text);
}

.stat-critical .stat-value {
  color: var(--color-danger);
}

.stat-major .stat-value {
  color: var(--color-warning);
}

.stat-minor .stat-value {
  color: var(--color-primary);
}

.stat-unverified .stat-value {
  color: var(--color-warning);
}

.judge-info {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-muted);
  word-break: break-word;
}

.panel .info-bar {
  margin-top: 12px;
}

/* 修复队列 */
.fix-queue {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.fix-group h3 {
  color: var(--color-text);
}

.fix-items {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--color-text);
  word-break: break-word;
}

.report-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.export-links {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.failed-links {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
</style>
