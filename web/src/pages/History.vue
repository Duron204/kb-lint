<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { RouterLink } from "vue-router";

import { deleteRun, listRuns } from "../api";
import ScoreChart from "../components/ScoreChart.vue";
import { formatDateTime, formatScore } from "../lib/format";
import type { RunSummary } from "../types";

const runs = ref<RunSummary[]>([]);
const loading = ref(true);
const loadError = ref("");
const sourceFilter = ref("");
const deletingId = ref<string | null>(null);
const deleteError = ref("");
let refreshTimer: ReturnType<typeof setInterval> | null = null;

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function stopPolling(): void {
  if (refreshTimer !== null) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }
}

function syncPolling(): void {
  const hasRunning = runs.value.some((run) => run.status === "running");
  if (hasRunning && refreshTimer === null) {
    refreshTimer = setInterval(() => {
      void loadRuns(true);
    }, 3000);
  } else if (!hasRunning) {
    stopPolling();
  }
}

const sourceOptions = computed<string[]>(() =>
  Array.from(new Set(runs.value.map((run) => run.source_label))),
);

const filteredRuns = computed<RunSummary[]>(() => {
  if (sourceFilter.value === "") return runs.value;
  return runs.value.filter((run) => run.source_label === sourceFilter.value);
});

async function loadRuns(silent = false): Promise<void> {
  if (!silent) {
    loading.value = true;
    loadError.value = "";
  }
  try {
    const res = await listRuns();
    runs.value = res.runs;
    loadError.value = "";
    if (
      sourceFilter.value !== "" &&
      !res.runs.some((run) => run.source_label === sourceFilter.value)
    ) {
      sourceFilter.value = "";
    }
  } catch (err) {
    if (!silent) loadError.value = errorMessage(err);
  } finally {
    loading.value = false;
    syncPolling();
  }
}

function runPath(id: string): string {
  return `/runs/${encodeURIComponent(id)}`;
}

async function handleDelete(run: RunSummary): Promise<void> {
  const label = `${run.source_label}（${formatDateTime(run.created_at)}）`;
  if (!window.confirm(`确定删除体检记录「${label}」吗？删除后将无法恢复。`)) {
    return;
  }
  deletingId.value = run.id;
  deleteError.value = "";
  try {
    await deleteRun(run.id);
    await loadRuns(true);
  } catch (err) {
    deleteError.value = errorMessage(err);
  } finally {
    deletingId.value = null;
  }
}

onMounted(() => {
  void loadRuns();
});

onUnmounted(() => {
  stopPolling();
});
</script>

<template>
  <section class="page history">
    <div class="page-head">
      <div>
        <h1>历史记录</h1>
        <p>查看往次体检的健康分趋势与管理历史报告。</p>
      </div>
      <div class="page-actions">
        <button
          type="button"
          class="btn-secondary"
          :disabled="loading"
          @click="loadRuns()"
        >
          {{ loading ? "刷新中…" : "刷新" }}
        </button>
        <RouterLink to="/" class="btn-secondary">新建体检</RouterLink>
      </div>
    </div>

    <div v-if="loadError" class="error-bar" role="alert">
      <span>✗ {{ loadError }}</span>
      <button type="button" class="btn-secondary" @click="loadRuns()">
        重试
      </button>
    </div>

    <p v-if="loading && runs.length === 0" class="hint">
      正在加载历史记录…
    </p>

    <div
      v-else-if="!loading && !loadError && runs.length === 0"
      class="empty-state"
    >
      还没有体检记录，<RouterLink to="/">去新建一次体检吧</RouterLink>
    </div>

    <template v-else-if="runs.length > 0">
      <section class="panel chart-panel">
        <div class="panel-head">
          <h2>健康分趋势</h2>
          <label class="filter-field">
            <span>数据源</span>
            <select v-model="sourceFilter">
              <option value="">全部数据源</option>
              <option
                v-for="source in sourceOptions"
                :key="source"
                :value="source"
              >
                {{ source }}
              </option>
            </select>
          </label>
        </div>
        <ScoreChart :runs="filteredRuns" />
      </section>

      <div v-if="deleteError" class="error-bar" role="alert">
        <span>✗ {{ deleteError }}</span>
      </div>

      <div class="panel table-panel">
        <div class="table-wrap">
          <table class="runs-table">
            <thead>
              <tr>
                <th>时间</th>
                <th>数据源</th>
                <th>判官</th>
                <th>健康分</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="filteredRuns.length === 0">
                <td colspan="6" class="empty-row">该数据源暂无记录</td>
              </tr>
              <tr v-for="run in filteredRuns" :key="run.id">
                <td class="cell-time">{{ formatDateTime(run.created_at) }}</td>
                <td class="cell-source">{{ run.source_label }}</td>
                <td class="cell-judge">{{ run.judge_model ?? "确定性模式" }}</td>
                <td class="cell-score">{{ formatScore(run.score) }}</td>
                <td>
                  <template v-if="run.status === 'done'">
                    <span class="status-text status-done">完成</span>
                    <span
                      v-if="run.gate_passed === true"
                      class="gate-badge gate-pass"
                    >
                      门禁通过
                    </span>
                    <span
                      v-else-if="run.gate_passed === false"
                      class="gate-badge gate-fail"
                      :title="run.gate_reasons.join('；')"
                    >
                      门禁未通过
                    </span>
                  </template>
                  <template v-else-if="run.status === 'failed'">
                    <span
                      class="status-text status-failed"
                      :title="run.error ?? ''"
                    >
                      失败
                    </span>
                    <span
                      v-if="run.error"
                      class="run-error"
                      :title="run.error"
                    >
                      {{ run.error }}
                    </span>
                  </template>
                  <RouterLink
                    v-else
                    class="status-text status-running"
                    :to="runPath(run.id)"
                  >
                    运行中
                  </RouterLink>
                </td>
                <td class="cell-actions">
                  <RouterLink :to="runPath(run.id)" class="action-link">
                    查看
                  </RouterLink>
                  <button
                    v-if="run.status !== 'running'"
                    type="button"
                    class="btn-danger btn-small"
                    :disabled="deletingId === run.id"
                    @click="handleDelete(run)"
                  >
                    {{ deletingId === run.id ? "正在删除…" : "删除" }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.history {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.page-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.page-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.page-head h1 {
  margin: 0 0 4px;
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

.chart-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.panel-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.panel-head h2 {
  margin: 0;
  font-size: 16px;
}

.filter-field {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--color-text-muted);
}

.filter-field select {
  min-width: 180px;
  max-width: 320px;
  font: inherit;
  color: var(--color-text);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 5px 10px;
}

.filter-field select:focus {
  outline: 2px solid color-mix(in srgb, var(--color-primary) 35%, transparent);
  outline-offset: -1px;
  border-color: var(--color-primary);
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
  padding: 4px 10px;
  cursor: pointer;
  border: 1px solid color-mix(in srgb, var(--color-danger) 45%, transparent);
  background: var(--color-surface);
  color: var(--color-danger);
  white-space: nowrap;
}

.btn-danger:hover:not(:disabled) {
  background: color-mix(in srgb, var(--color-danger) 8%, var(--color-surface));
}

.btn-danger:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.btn-small {
  font-size: 13px;
}

.empty-state {
  padding: 32px 16px;
  text-align: center;
  color: var(--color-text-muted);
  background: var(--color-surface);
  border: 1px dashed var(--color-border);
  border-radius: var(--radius);
}

.empty-state a {
  font-weight: 500;
}

.table-panel {
  padding: 0;
}

.table-wrap {
  overflow-x: auto;
}

.runs-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.runs-table th,
.runs-table td {
  padding: 10px 14px;
  text-align: left;
  vertical-align: middle;
  border-bottom: 1px solid var(--color-border);
}

.runs-table tbody tr:last-child td {
  border-bottom: none;
}

.runs-table th {
  font-weight: 600;
  color: var(--color-text-muted);
  background: var(--color-bg);
  white-space: nowrap;
}

.runs-table tbody tr:hover {
  background: color-mix(in srgb, var(--color-primary) 3%, var(--color-surface));
}

.cell-time {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.cell-source {
  word-break: break-word;
}

.cell-judge {
  white-space: nowrap;
}

.cell-score {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.empty-row {
  text-align: center;
  color: var(--color-text-muted);
  padding: 24px 14px;
}

.status-text {
  font-weight: 500;
  white-space: nowrap;
}

.status-done {
  color: var(--color-success);
}

.status-failed {
  color: var(--color-danger);
}

.status-running {
  color: var(--color-primary);
}

.gate-badge {
  display: inline-block;
  margin-left: 6px;
  font-size: 12px;
  font-weight: 600;
  border-radius: 999px;
  padding: 1px 8px;
  white-space: nowrap;
}

.gate-pass {
  color: var(--color-success);
  background: color-mix(in srgb, var(--color-success) 12%, transparent);
}

.gate-fail {
  color: var(--color-danger);
  background: color-mix(in srgb, var(--color-danger) 12%, transparent);
}

.run-error {
  display: inline-block;
  margin-left: 6px;
  max-width: 220px;
  vertical-align: bottom;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--color-text-muted);
}

.cell-actions {
  white-space: nowrap;
}

.action-link {
  margin-right: 10px;
  font-weight: 500;
}
</style>
