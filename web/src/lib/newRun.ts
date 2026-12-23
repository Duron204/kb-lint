/** 新建体检页的纯函数：表单默认值、请求载荷构造与高级选项解析。 */

import type { RunRequest, SourcePayload } from "../types";
import { joinFsPath } from "./format";

export interface NewRunForm {
  sourceType: "files" | "dify" | "qdrant";
  rootPath: string; // files：选中的允许根目录
  relPath: string; // files：相对路径，默认 "."
  baseUrl: string; // dify
  datasetId: string;
  apiKey: string;
  qdrantUrl: string;
  collection: string;
  judgeModel: string; // "" = 无判官（确定性模式）
  failUnder: string; // 输入框字符串，"" = 不启用
  failOn: "critical" | "major" | "minor" | "never";
  failOnUnverified: boolean;
  textField: string; // qdrant 高级选项，默认 "page_content"
  fieldMapText: string; // JSON 文本，默认 "{}"
  requiredMetadataText: string; // 逗号/换行分隔，默认 ""
}

export function initialForm(): NewRunForm {
  return {
    sourceType: "files",
    rootPath: "",
    relPath: ".",
    baseUrl: "",
    datasetId: "",
    apiKey: "",
    qdrantUrl: "",
    collection: "",
    judgeModel: "",
    failUnder: "",
    failOn: "critical",
    failOnUnverified: false,
    textField: "page_content",
    fieldMapText: "{}",
    requiredMetadataText: "",
  };
}

export type ParseAdvancedResult =
  | {
      ok: true;
      fieldMap: Record<string, string[]>;
      requiredMetadata: string[];
    }
  | { ok: false; error: string };

/**
 * 解析 qdrant 高级选项：`field_map` 必须为 JSON 对象，值可为字符串数组或单个字符串；
 * `required_metadata` 按逗号（中英文）/空白拆分。
 */
export function parseAdvanced(form: NewRunForm): ParseAdvancedResult {
  const raw = form.fieldMapText.trim() === "" ? "{}" : form.fieldMapText;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    return { ok: false, error: `field_map 不是合法的 JSON：${detail}` };
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { ok: false, error: "field_map 顶层必须是 JSON 对象（键值映射）" };
  }

  const fieldMap: Record<string, string[]> = {};
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof value === "string") {
      fieldMap[key] = [value];
    } else if (
      Array.isArray(value) &&
      value.every((item): item is string => typeof item === "string")
    ) {
      fieldMap[key] = value;
    } else {
      return {
        ok: false,
        error: `field_map 中 "${key}" 的值必须是字符串或字符串数组`,
      };
    }
  }

  const requiredMetadata = form.requiredMetadataText
    .split(/[,，\s]+/)
    .map((item) => item.trim())
    .filter((item) => item !== "");

  return { ok: true, fieldMap, requiredMetadata };
}

/** 按当前数据源类型构造 SourcePayload，只发送该类型允许的键（服务端 extra=forbid）。 */
export function sourcePayloadFromForm(form: NewRunForm): SourcePayload {
  if (form.sourceType === "files") {
    return {
      type: "files",
      path: joinFsPath(form.rootPath, form.relPath),
    };
  }
  if (form.sourceType === "dify") {
    return {
      type: "dify",
      base_url: form.baseUrl || null,
      dataset_id: form.datasetId,
      api_key: form.apiKey || null,
    };
  }
  const advanced = parseAdvanced(form);
  return {
    type: "qdrant",
    url: form.qdrantUrl,
    collection: form.collection,
    text_field: form.textField.trim() || "page_content",
    field_map: advanced.ok ? advanced.fieldMap : {},
    required_metadata: advanced.ok ? advanced.requiredMetadata : [],
  };
}

export function runRequestFromForm(form: NewRunForm): RunRequest {
  const failUnderText = form.failUnder.trim();
  return {
    source: sourcePayloadFromForm(form),
    judge: form.judgeModel ? { model: form.judgeModel } : null,
    thresholds: {
      fail_under: failUnderText === "" ? null : Number(failUnderText),
      fail_on: form.failOn,
      fail_on_unverified: form.failOnUnverified,
    },
    max_candidates: 200,
    judge_max_pairs: 100,
  };
}

/** 相对目录浏览：进入当前目录下的子目录。 */
export function enterSubdir(current: string, name: string): string {
  if (current === "." || current === "") return name;
  const trimmed = current.replace(/\/+$/, "");
  if (trimmed === "" || trimmed === ".") return name;
  return `${trimmed}/${name}`;
}

/** 常见 embedding / 向量模型命名；判官只应看到可对话（chat）模型。 */
const EMBEDDING_MODEL_RE = /(^|[-_:])(bge|e5|gte|minilm)([-_:.]|$)|embed/i;

/** 过滤掉 embedding 模型，避免在下拉里选中后判官调用全部失败。 */
export function filterJudgeModels(models: string[]): string[] {
  return models.filter((model) => !EMBEDDING_MODEL_RE.test(model));
}
