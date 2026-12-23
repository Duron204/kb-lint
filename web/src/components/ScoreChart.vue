<script setup lang="ts">
import * as echarts from "echarts";
import type { EChartsOption, EChartsType } from "echarts";
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";

import { formatShortDateTime } from "../lib/format";
import type { RunSummary } from "../types";

const props = defineProps<{ runs: RunSummary[] }>();

interface ChartPoint {
  time: number;
  label: string;
  source: string;
  score: number;
}

/** 只保留已完成且分数为数字的记录，按创建时间升序。 */
const sortedPoints = computed<ChartPoint[]>(() =>
  props.runs
    .filter((run) => run.status === "done" && typeof run.score === "number")
    .map((run) => {
      const parsed = new Date(run.created_at).getTime();
      return {
        time: Number.isNaN(parsed) ? 0 : parsed,
        label: formatShortDateTime(run.created_at),
        source: run.source_label,
        score: run.score as number,
      };
    })
    .sort((a, b) => a.time - b.time),
);

const hasData = computed(() => sortedPoints.value.length > 0);

const container = ref<HTMLDivElement | null>(null);
let chart: EChartsType | null = null;

function buildOption(): EChartsOption {
  const points = sortedPoints.value;
  const keys = Array.from(new Set(points.map((point) => point.time))).sort(
    (a, b) => a - b,
  );
  const labelByKey = new Map<number, string>();
  for (const point of points) {
    if (!labelByKey.has(point.time)) labelByKey.set(point.time, point.label);
  }
  const categories = keys.map((key) => labelByKey.get(key) ?? "");
  const sources = Array.from(new Set(points.map((point) => point.source)));

  const series = sources.map((source) => {
    const scoreByKey = new Map<number, number>();
    for (const point of points) {
      if (point.source === source) scoreByKey.set(point.time, point.score);
    }
    return {
      name: source,
      type: "line" as const,
      smooth: true,
      connectNulls: true,
      symbolSize: 6,
      data: keys.map((key) => scoreByKey.get(key) ?? null),
    };
  });

  return {
    tooltip: { trigger: "axis" },
    legend: { show: true, top: 0, type: "scroll" },
    grid: { left: 12, right: 20, top: 40, bottom: 8, containLabel: true },
    xAxis: {
      type: "category",
      boundaryGap: false,
      data: categories,
      axisLabel: { color: "#646a73" },
    },
    yAxis: {
      type: "value",
      min: 0,
      max: 100,
      axisLabel: { color: "#646a73" },
    },
    series,
  };
}

function disposeChart(): void {
  if (chart) {
    chart.dispose();
    chart = null;
  }
}

function renderChart(): void {
  if (!hasData.value) {
    disposeChart();
    return;
  }
  if (!container.value) return;
  if (!chart) {
    chart = echarts.init(container.value);
  }
  chart.setOption(buildOption(), true);
}

function handleResize(): void {
  chart?.resize();
}

watch(
  () => sortedPoints.value,
  async () => {
    await nextTick();
    renderChart();
  },
);

onMounted(() => {
  renderChart();
  window.addEventListener("resize", handleResize);
});

onUnmounted(() => {
  window.removeEventListener("resize", handleResize);
  disposeChart();
});
</script>

<template>
  <div class="score-chart">
    <div v-if="hasData" ref="container" class="chart-container"></div>
    <p v-else class="chart-empty">暂无已完成的体检，暂无趋势可展示</p>
  </div>
</template>

<style scoped>
.score-chart {
  width: 100%;
}

.chart-container {
  width: 100%;
  height: 280px;
}

.chart-empty {
  margin: 0;
  padding: 32px 16px;
  text-align: center;
  color: var(--color-text-muted);
  font-size: 13px;
  border: 1px dashed var(--color-border);
  border-radius: var(--radius);
  background: var(--color-bg);
}
</style>
