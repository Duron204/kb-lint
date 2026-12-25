<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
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
  parseFailUnder,
  relativeToRoot,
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
const rootsLoading = ref(true);
const rootsError = ref("");
const browsing = ref(false);
const browsePath = ref("");
const browseParent = ref<string | null>(null);
const browseDirs = ref<string[]>([]);
const browseError = ref("");
const browseLoading = ref(false);

const selectedRoot = computed(
  () => roots.value.find((root) => root.path === form.rootPath) ?? null,
);
const selectedRootError = computed(() => selectedRoot.value?.error ?? "");
const demoRoot = computed(
  () => roots.value.find((root) => root.dirs.includes("dirty-kb")) ?? null,
);
const hasDemoDir = computed(() => demoRoot.value !== null);

// 判官
const judgeLoading = ref(true);
const judgeModels = ref<string[]>([]);
const judgeAvailable = ref(true);
const judgeBaseUrl = ref("");
const judgeError = ref("");
const judgeNoModels = computed(
  () => judgeAvailable.value && !judgeLoading.value && judgeModels.value.length === 0,
);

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
  rootsLoading.value = true;
  rootsError.value = "";
  try {
    const res = await getFsRoots();
    roots.value = res.roots;
    if (!form.rootPath && res.roots.length > 0) {
      form.rootPath = res.roots[0].path;
    }
  } catch (err) {
    rootsError.value = errorMessage(err);
  } finally {
    rootsLoading.value = false;
  }
}

async function loadJudgeStatus(): Promise<void> {
  judgeLoading.value = true;
  try {
    const status = await getJudgeStatus();
    judgeAvailable.value = status.available;
    judgeModels.value = filterJudgeModels(status.models);
    judgeBaseUrl.value = status.base_url;
    judgeError.value = status.error ?? "";
  } catch {
    judgeAvailable.value = false;
    judgeModels.value = [];
    judgeError.value = "无法获取判官状态";
  } finally {
    judgeLoading.value = false;
  }
}

function validateForm(): string {
  if (form.sourceType === "files") {
    if (!form.rootPath) return "请选择根目录";
    if (selectedRootError.value) return selectedRootError.value;
  }
  const failUnder = parseFailUnder(form.failUnder);
  if (!failUnder.ok) {
    return failUnder.error;
  }
  if (form.sourceType === "dify" && !form.datasetId.trim()) {
    return "请填写 Dify 数据集 ID";
  }
  if (form.sourceType === "qdrant") {
    if (!form.qdrantUrl.trim()) {
      return "请填写 Qdrant 地址";
    }
    if (!form.collection.trim()) {
      return "请填写 Qdrant 集合名称";
    }
    const parsed = parseAdvanced(form);
    if (!parsed.ok) {
      return parsed.error;
    }
  }
  return "";
}

function useDemo(): void {
  const root = demoRoot.value;
  if (!root) return;
  form.rootPath = root.path;
  form.relPath = "dirty-kb";
  if (browsing.value) {
    void loadBrowse();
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
    browseParent.value = data.parent;
    browseDirs.value = data.dirs;
  } catch (err) {
    browsePath.value = "";
    browseParent.value = null;
    browseDirs.value = [];
    browseError.value = errorMessage(err);
  } finally {
    browseLoading.value = false;
  }
}

async function goParent(): Promise<void> {
  if (!browseParent.value) return;
  form.relPath = relativeToRoot(form.rootPath, browseParent.value);
  await loadBrowse();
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
  const validationError = validateForm();
  if (validationError) {
    testResult.value = { ok: false, text: `✗ ${validationError}` };
    return;
  }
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
  const validationError = validateForm();
  if (validationError) {
    submitError.value = validationError;
    return;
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

watch(
  form,
  () => {
    testResult.value = null;
    submitError.value = "";
  },
  { deep: true },
);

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
            <select
              id="root-path"
              v-model="form.rootPath"
              :disabled="rootsLoading"
              @change="onRootChange"
            >
              <option value="" disabled>
                {{ rootsLoading ? "正在加载目录…" : "请选择根目录" }}
              </option>
              <option v-for="root in roots" :key="root.path" :value="root.path">
                {{ root.name }}（{{ root.path }}）{{ root.readable ? "" : " ⚠ 不可用" }}
              </option>
            </select>
            <div v-if="rootsError" class="inline-error">
              <p class="error-text">✗ {{ rootsError }}</p>
              <button type="button" class="btn-secondary btn-small" @click="loadRoots">
                重试
              </button>
            </div>
            <p v-else-if="!rootsLoading && roots.length === 0" class="hint">
              未配置允许访问的根目录，请设置环境变量 KBLINT_ALLOWED_ROOTS 后重启服务。
            </p>
            <div v-else-if="!rootsLoading && selectedRootError" class="inline-error">
              <p class="error-text">✗ {{ selectedRootError }}</p>
              <button type="button" class="btn-secondary btn-small" @click="loadRoots">
                重新检测
              </button>
            </div>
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
            <p class="hint">
              相对根目录的路径，「.」表示根目录本身；指向子目录时填子目录名。
            </p>
            <p v-if="hasDemoDir" class="demo-hint">
              没有准备文档？示例知识库已挂载在
              <code>{{ demoRoot?.path }}/dirty-kb</code>。
              <button type="button" class="link-btn" @click="useDemo">
                填入示例 dirty-kb 体验
              </button>
            </p>
          </div>

          <div v-if="browsing" class="browser">
            <div class="browser-head">
              <p class="browser-path">
                当前目录：<code>{{ browsePath || "（未知）" }}</code>
              </p>
              <button
                v-if="browseParent"
                type="button"
                class="btn-secondary btn-small"
                @click="goParent"
              >
                返回上级
              </button>
            </div>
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
            <label for="dify-base-url">API 地址</label>
            <input
              id="dify-base-url"
              v-model="form.baseUrl"
              type="text"
              placeholder="http://host.docker.internal/v1"
            />
            <p class="hint">
              容器内访问宿主机上的 Dify / Qdrant 用 <code>host.docker.internal</code>；同 compose 网络可直接填服务名。留空默认 http://localhost/v1。
            </p>
          </div>
          <div class="field">
            <label for="dify-dataset-id">数据集 ID</label>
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
              placeholder="http://host.docker.internal:6333"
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
            :disabled="testing || submitting"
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
        <legend>AI 复核（可选）</legend>
        <div class="field">
          <label for="judge-model">复核模型</label>
          <select id="judge-model" v-model="form.judgeModel" :disabled="judgeLoading">
            <option value="">不使用判官（确定性模式）</option>
            <option v-for="model in judgeModels" :key="model" :value="model">
              {{ model }}
            </option>
          </select>
          <p class="hint">
            确定性模式只跑 7 类规则；选择本地 Ollama 对话模型后，会额外复核矛盾、同义重复与多版本候选。
          </p>
          <p v-if="judgeLoading" class="hint">正在检测 Ollama…</p>
          <p v-else-if="!judgeAvailable" class="hint">
            {{ judgeError || "未检测到 Ollama" }}
            <template v-if="judgeBaseUrl">（{{ judgeBaseUrl }}）</template>；可先用确定性模式，或检查 Ollama 后
            <button type="button" class="link-btn" @click="loadJudgeStatus">
              重新检测
            </button>
            。
          </p>
          <p v-else-if="judgeNoModels" class="hint">
            已连接 Ollama，但没有可用的对话模型。请先运行
            <code>ollama pull qwen3:4b</code>（纯容器 Ollama 用
            <code>docker compose exec ollama ollama pull qwen3:4b</code>），再
            <button type="button" class="link-btn" @click="loadJudgeStatus">
              重新检测
            </button>
            。
          </p>
          <p v-else class="hint">
            请选择对话模型（如 qwen3:4b、qwen2.5-coder）；embedding 模型不会列出。
            <button type="button" class="link-btn" @click="loadJudgeStatus">
              重新检测
            </button>
          </p>
        </div>
      </fieldset>

      <fieldset class="section">
        <legend>通过门槛</legend>
        <div class="threshold-grid">
          <div class="field">
            <label for="fail-under">最低健康分</label>
            <input
              id="fail-under"
              v-model="form.failUnder"
              type="number"
              min="0"
              max="100"
              placeholder="如 80，留空不启用"
            />
            <p class="hint">0–100 的整数；健康分低于该值即门禁不通过，留空不启用。</p>
          </div>
          <div class="field">
            <label for="fail-on">未通过的最低严重级别</label>
            <select id="fail-on" v-model="form.failOn">
              <option value="critical">严重</option>
              <option value="major">主要</option>
              <option value="minor">轻微</option>
              <option value="never">从不</option>
            </select>
            <p class="hint">存在不低于该严重度的已确认问题即门禁不通过；“从不”表示不按严重度拦截。</p>
          </div>
        </div>
        <label class="checkbox-row">
          <input v-model="form.failOnUnverified" type="checkbox" />
          <span>待复核项也视为未通过</span>
        </label>
        <label class="checkbox-row">
          <input v-model="form.failOnEmpty" type="checkbox" />
          <span>空知识库（0 篇文档）视为未通过</span>
        </label>
      </fieldset>

      <details class="advanced">
        <summary>高级选项</summary>
        <div class="advanced-body">
          <div v-if="form.sourceType === 'qdrant'" class="field">
            <label for="text-field">文本字段</label>
            <input
              id="text-field"
              v-model="form.textField"
              type="text"
              placeholder="page_content"
            />
          </div>
          <div class="field">
            <label for="field-map">字段映射（JSON）</label>
            <textarea
              id="field-map"
              v-model="form.fieldMapText"
              rows="4"
              spellcheck="false"
              placeholder='{"doc_id": ["document_id", "doc_id"]}'
            ></textarea>
            <p class="hint">
              仅 Qdrant 使用（field_map）；值可以是字符串数组或单个字符串。
            </p>
          </div>
          <div class="field">
            <label for="required-metadata">必需元数据</label>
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

.inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.demo-hint {
  margin: 0;
  font-size: 13px;
  color: var(--color-text-muted);
}

.demo-hint code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  background: var(--color-bg);
  border-radius: 4px;
  padding: 1px 5px;
}

.link-btn {
  border: none;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--color-primary);
  font-weight: 500;
  cursor: pointer;
}

.link-btn:hover {
  text-decoration: underline;
}

.btn-small {
  padding: 3px 10px;
  font-size: 12px;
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

.hint code {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  background: var(--color-bg);
  border-radius: 4px;
  padding: 1px 5px;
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

.browser-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.browser-path {
  margin: 0;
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
