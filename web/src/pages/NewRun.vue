<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import {
  createRun,
  getFsRoots,
  getJudgeStatus,
  listFsDir,
  testSource,
} from "../api";
import type { FsRoot } from "../types";
import { joinFsPath } from "../lib/format";
import {
  enterSubdir,
  filterJudgeModels,
  initialForm,
  parseAdvanced,
  runRequestFromForm,
  sourcePayloadFromForm,
  type NewRunForm,
} from "../lib/newRun";

const router = useRouter();
const form = reactive<NewRunForm>(initialForm());

const sourceOptions: ReadonlyArray<{
  value: NewRunForm["sourceType"];
  label: string;
}> = [
  { value: "files", label: "本地目录" },
  { value: "dify", label: "Dify 知识库" },
  { value: "qdrant", label: "Qdrant 集合" },
];

// 本地目录
const roots = ref<FsRoot[]>([]);
const rootsError = ref("");
const browsing = ref(false);
const browsePath = ref("");
const browseDirs = ref<string[]>([]);
const browseError = ref("");
const browseLoading = ref(false);

// 判官
const judgeModels = ref<string[]>([]);
const judgeAvailable = ref(true);

// 高级选项错误（仅 qdrant 时展示并阻止提交）
const advancedError = computed(() => {
  const result = parseAdvanced(form);
  return result.ok ? "" : result.error;
});

// 测试连接
const testing = ref(false);
const testResult = ref<{ ok: boolean; text: string } | null>(null);

// 提交
const submitting = ref(false);
const submitError = ref("");

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

async function loadRoots(): Promise<void> {
  try {
    const res = await getFsRoots();
    roots.value = res.roots;
    if (!form.rootPath && res.roots.length > 0) {
      form.rootPath = res.roots[0].path;
    }
  } catch (err) {
    rootsError.value = errorMessage(err);
  }
}

async function loadJudgeStatus(): Promise<void> {
  try {
    const status = await getJudgeStatus();
    judgeAvailable.value = status.available;
    judgeModels.value = filterJudgeModels(status.models);
  } catch {
    judgeAvailable.value = false;
    judgeModels.value = [];
  }
}

async function loadBrowse(): Promise<void> {
  if (!form.rootPath) {
    browsePath.value = "";
    browseDirs.value = [];
    browseError.value = "请先选择根目录";
    return;
  }
  browseLoading.value = true;
  browseError.value = "";
  try {
    const data = await listFsDir(joinFsPath(form.rootPath, form.relPath));
    browsePath.value = data.path;
    browseDirs.value = data.dirs;
  } catch (err) {
    browsePath.value = "";
    browseDirs.value = [];
    browseError.value = errorMessage(err);
  } finally {
    browseLoading.value = false;
  }
}

async function toggleBrowse(): Promise<void> {
  browsing.value = !browsing.value;
  if (browsing.value) {
    await loadBrowse();
  }
}

async function enterDir(name: string): Promise<void> {
  form.relPath = enterSubdir(form.relPath, name);
  await loadBrowse();
}

async function onRootChange(): Promise<void> {
  form.relPath = ".";
  if (browsing.value) {
    await loadBrowse();
  }
}

async function handleTest(): Promise<void> {
  testing.value = true;
  testResult.value = null;
  try {
    const res = await testSource(sourcePayloadFromForm(form));
    if (res.ok) {
      testResult.value = {
        ok: true,
        text: `✓ 连接成功：${res.label}（${res.documents} 篇文档，${res.chunks} 块）`,
      };
    } else {
      testResult.value = { ok: false, text: `✗ ${res.error}` };
    }
  } catch (err) {
    testResult.value = { ok: false, text: `✗ ${errorMessage(err)}` };
  } finally {
    testing.value = false;
  }
}

async function handleSubmit(): Promise<void> {
  submitError.value = "";
  if (form.sourceType === "files" && !form.rootPath) {
    submitError.value = "请选择根目录";
    return;
  }
  if (form.sourceType === "qdrant") {
    const parsed = parseAdvanced(form);
    if (!parsed.ok) {
      submitError.value = parsed.error;
      return;
    }
  }
  submitting.value = true;
  try {
    const res = await createRun(runRequestFromForm(form));
    await router.push(`/runs/${res.run_id}`);
  } catch (err) {
    submitError.value = errorMessage(err);
  } finally {
    submitting.value = false;
  }
}

onMounted(() => {
  void loadRoots();
  void loadJudgeStatus();
});
</script>

<template>
  <section class="page new-run">
    <h1>新建体检</h1>
    <p class="page-desc">配置知识库来源并启动一次体检。</p>

    <form class="panel" @submit.prevent="handleSubmit">
      <fieldset class="section">
        <legend>数据源</legend>

        <div class="source-tabs" role="radiogroup" aria-label="数据源类型">
          <label
            v-for="opt in sourceOptions"
            :key="opt.value"
            class="source-tab"
            :class="{ active: form.sourceType === opt.value }"
          >
            <input
              v-model="form.sourceType"
              type="radio"
              name="source-type"
              :value="opt.value"
            />
            <span>{{ opt.label }}</span>
          </label>
        </div>

        <!-- 本地目录 -->
        <div v-if="form.sourceType === 'files'" class="field-group">
          <div class="field">
            <label for="root-path">根目录</label>
            <select id="root-path" v-model="form.rootPath" @change="onRootChange">
              <option value="" disabled>请选择根目录</option>
              <option v-for="root in roots" :key="root.path" :value="root.path">
                {{ root.name }}（{{ root.path }}）
              </option>
            </select>
            <p v-if="rootsError" class="error-text">✗ {{ rootsError }}</p>
            <p v-else-if="roots.length === 0" class="hint">
              未配置允许访问的根目录，请设置环境变量 KBLINT_ALLOWED_ROOTS 后重启服务。
            </p>
          </div>

          <div class="field">
            <label for="rel-path">相对路径</label>
            <div class="inline-row">
              <input
                id="rel-path"
                v-model="form.relPath"
                type="text"
                placeholder="."
              />
              <button
                type="button"
                class="btn-secondary"
                @click="toggleBrowse"
              >
                {{ browsing ? "收起浏览" : "浏览" }}
              </button>
            </div>
            <p class="hint">相对根目录的路径，「.」表示根目录本身。</p>
          </div>

          <div v-if="browsing" class="browser">
            <p class="browser-path">
              当前目录：<code>{{ browsePath || "（未知）" }}</code>
            </p>
            <p v-if="browseLoading" class="hint">正在加载…</p>
            <p v-else-if="browseError" class="error-text">✗ {{ browseError }}</p>
            <p v-else-if="browseDirs.length === 0" class="hint">
              此目录下没有子目录。
            </p>
            <div v-else class="browser-dirs">
              <button
                v-for="dir in browseDirs"
                :key="dir"
                type="button"
                class="dir-btn"
                @click="enterDir(dir)"
              >
                {{ dir }}
              </button>
            </div>
          </div>
        </div>

        <!-- Dify 知识库 -->
        <div v-else-if="form.sourceType === 'dify'" class="field-group">
          <div class="field">
            <label for="dify-base-url">API 地址（base_url）</label>
            <input
              id="dify-base-url"
              v-model="form.baseUrl"
              type="text"
              placeholder="http://localhost/v1"
            />
          </div>
          <div class="field">
            <label for="dify-dataset-id">数据集 ID（dataset_id）</label>
            <input id="dify-dataset-id" v-model="form.datasetId" type="text" />
          </div>
          <div class="field">
            <label for="dify-api-key">API Key</label>
            <input
              id="dify-api-key"
              v-model="form.apiKey"
              type="password"
              autocomplete="off"
              placeholder="留空则读服务器环境变量 DIFY_API_KEY"
            />
          </div>
        </div>

        <!-- Qdrant 集合 -->
        <div v-else class="field-group">
          <div class="field">
            <label for="qdrant-url">Qdrant 地址</label>
            <input
              id="qdrant-url"
              v-model="form.qdrantUrl"
              type="text"
              placeholder="http://localhost:6333"
            />
          </div>
          <div class="field">
            <label for="qdrant-collection">集合名称</label>
            <input id="qdrant-collection" v-model="form.collection" type="text" />
          </div>
        </div>

        <div class="test-row">
          <button
            type="button"
            class="btn-secondary"
            :disabled="testing"
            @click="handleTest"
          >
            {{ testing ? "正在测试…" : "测试连接" }}
          </button>
          <p
            v-if="testResult"
            class="test-result"
            :class="testResult.ok ? 'success-text' : 'error-text'"
            role="status"
          >
            {{ testResult.text }}
          </p>
        </div>
      </fieldset>

      <fieldset class="section">
        <legend>判官</legend>
        <div class="field">
          <label for="judge-model">判官模型</label>
          <select id="judge-model" v-model="form.judgeModel">
            <option value="">不使用判官（确定性模式）</option>
            <option v-for="model in judgeModels" :key="model" :value="model">
              {{ model }}
            </option>
          </select>
          <p v-if="!judgeAvailable" class="hint">
            未检测到本机 Ollama，可先用确定性模式
          </p>
          <p v-else class="hint">
            请选择对话模型（如 qwen3:4b、qwen2.5-coder）；embedding 模型不会列出
          </p>
        </div>
      </fieldset>

      <fieldset class="section">
        <legend>通过门槛</legend>
        <div class="threshold-grid">
          <div class="field">
            <label for="fail-under">最低健康分（fail-under）</label>
            <input
              id="fail-under"
              v-model="form.failUnder"
              type="number"
              min="0"
              max="100"
              placeholder="如 80，留空不启用"
            />
          </div>
          <div class="field">
            <label for="fail-on">视为未通过的最低严重级别（fail-on）</label>
            <select id="fail-on" v-model="form.failOn">
              <option value="critical">严重</option>
              <option value="major">主要</option>
              <option value="minor">轻微</option>
              <option value="never">从不</option>
            </select>
          </div>
        </div>
        <label class="checkbox-row">
          <input v-model="form.failOnUnverified" type="checkbox" />
          <span>待复核项也视为未通过</span>
        </label>
      </fieldset>

      <details class="advanced">
        <summary>高级选项</summary>
        <div class="advanced-body">
          <div v-if="form.sourceType === 'qdrant'" class="field">
            <label for="text-field">文本字段（text_field）</label>
            <input
              id="text-field"
              v-model="form.textField"
              type="text"
              placeholder="page_content"
            />
          </div>
          <div class="field">
            <label for="field-map">字段映射（field_map，JSON）</label>
            <textarea
              id="field-map"
              v-model="form.fieldMapText"
              rows="4"
              spellcheck="false"
              placeholder='{"doc_id": ["document_id", "doc_id"]}'
            ></textarea>
            <p class="hint">
              仅 Qdrant 使用；值可以是字符串数组或单个字符串。
            </p>
          </div>
          <div class="field">
            <label for="required-metadata">必需元数据（required_metadata）</label>
            <input
              id="required-metadata"
              v-model="form.requiredMetadataText"
              type="text"
              placeholder="逗号或换行分隔，如 source, page"
            />
          </div>
          <p
            v-if="form.sourceType === 'qdrant' && advancedError"
            class="error-text"
            role="alert"
          >
            ✗ {{ advancedError }}
          </p>
        </div>
      </details>

      <div v-if="submitError" class="error-bar" role="alert">
        ✗ {{ submitError }}
      </div>

      <div class="actions">
        <button type="submit" class="btn-primary" :disabled="submitting">
          {{ submitting ? "正在提交…" : "开始体检" }}
        </button>
      </div>
    </form>

    <p class="sharing-notice">
      报告与修复队列包含知识库原文片段，请勿公开分享
    </p>
  </section>
</template>

<style scoped>
.new-run {
  max-width: 760px;
}

.page-desc {
  margin-bottom: 20px;
}

.panel {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius);
  padding: 20px 24px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.section {
  border: none;
  border-top: 1px solid var(--color-border);
  margin: 0;
  padding: 16px 0 0;
}

.section:first-of-type {
  border-top: none;
  padding-top: 0;
}

.section legend {
  font-weight: 600;
  font-size: 15px;
  margin-bottom: 12px;
  padding: 0;
}

.field-group {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field > label {
  font-weight: 500;
}

input[type="text"],
input[type="password"],
input[type="number"],
select,
textarea {
  width: 100%;
  font: inherit;
  color: var(--color-text);
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 7px 10px;
}

input:focus,
select:focus,
textarea:focus {
  outline: 2px solid color-mix(in srgb, var(--color-primary) 35%, transparent);
  outline-offset: -1px;
  border-color: var(--color-primary);
}

textarea {
  resize: vertical;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 13px;
}

.source-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}

.source-tab {
  position: relative;
  cursor: pointer;
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 7px 16px;
  font-weight: 500;
  color: var(--color-text-muted);
  background: var(--color-bg);
  user-select: none;
}

.source-tab input {
  position: absolute;
  opacity: 0;
  pointer-events: none;
}

.source-tab.active {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: color-mix(in srgb, var(--color-primary) 8%, var(--color-surface));
}

.source-tab:focus-within {
  outline: 2px solid color-mix(in srgb, var(--color-primary) 45%, transparent);
  outline-offset: 2px;
}

.inline-row {
  display: flex;
  gap: 8px;
}

.inline-row > input {
  flex: 1;
}

.hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 13px;
}

.error-text {
  margin: 0;
  color: var(--color-danger);
  font-size: 13px;
  word-break: break-word;
}

.success-text {
  margin: 0;
  color: var(--color-success);
  font-size: 13px;
  word-break: break-word;
}

.browser {
  border: 1px dashed var(--color-border);
  border-radius: 6px;
  padding: 12px;
  background: var(--color-bg);
}

.browser-path {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--color-text-muted);
  word-break: break-all;
}

.browser-path code {
  color: var(--color-text);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}

.browser-dirs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.dir-btn {
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  border-radius: 6px;
  padding: 5px 12px;
  font: inherit;
  color: var(--color-text);
  cursor: pointer;
}

.dir-btn:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.test-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 16px;
}

.threshold-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
  margin-bottom: 12px;
}

.checkbox-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}

.advanced {
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 14px;
}

.advanced summary {
  cursor: pointer;
  font-weight: 600;
}

.advanced-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-top: 14px;
}

.error-bar {
  border: 1px solid color-mix(in srgb, var(--color-danger) 35%, transparent);
  background: color-mix(in srgb, var(--color-danger) 8%, var(--color-surface));
  color: var(--color-danger);
  border-radius: 6px;
  padding: 10px 12px;
  word-break: break-word;
}

.actions {
  display: flex;
  justify-content: flex-end;
}

.btn-primary,
.btn-secondary {
  font: inherit;
  font-weight: 500;
  border-radius: 6px;
  padding: 8px 18px;
  cursor: pointer;
}

.btn-primary {
  border: 1px solid var(--color-primary);
  background: var(--color-primary);
  color: #fff;
}

.btn-secondary {
  border: 1px solid var(--color-border);
  background: var(--color-surface);
  color: var(--color-text);
  white-space: nowrap;
}

.btn-secondary:hover:not(:disabled) {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.btn-primary:disabled,
.btn-secondary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.sharing-notice {
  margin-top: 16px;
  text-align: center;
  color: var(--color-text-muted);
  font-size: 13px;
}
</style>
