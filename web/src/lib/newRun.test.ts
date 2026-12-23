import { describe, expect, it } from "vitest";

import {
  enterSubdir,
  filterJudgeModels,
  initialForm,
  parseAdvanced,
  runRequestFromForm,
  sourcePayloadFromForm,
  type NewRunForm,
} from "./newRun";

function formWith(overrides: Partial<NewRunForm>): NewRunForm {
  return { ...initialForm(), ...overrides };
}

describe("initialForm", () => {
  it("returns the documented defaults", () => {
    expect(initialForm()).toEqual({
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
    });
  });
});

describe("sourcePayloadFromForm", () => {
  it("builds a files payload with normalized relative path", () => {
    const payload = sourcePayloadFromForm(
      formWith({ sourceType: "files", rootPath: "D:\\docs", relPath: "./kb" }),
    );
    expect(payload).toEqual({ type: "files", path: "D:\\docs/kb" });
    expect(Object.keys(payload).sort()).toEqual(["path", "type"]);
    expect(payload.path?.endsWith("/kb")).toBe(true);
    expect(payload.path).not.toContain("./");
  });

  it("builds a dify payload with null api_key when empty and only dify keys", () => {
    const payload = sourcePayloadFromForm(
      formWith({
        sourceType: "dify",
        baseUrl: "http://localhost/v1",
        datasetId: "ds-1",
        apiKey: "",
      }),
    );
    expect(payload).toEqual({
      type: "dify",
      base_url: "http://localhost/v1",
      dataset_id: "ds-1",
      api_key: null,
    });
    expect(Object.keys(payload).sort()).toEqual([
      "api_key",
      "base_url",
      "dataset_id",
      "type",
    ]);
  });

  it("keeps a given dify api_key", () => {
    const payload = sourcePayloadFromForm(
      formWith({ sourceType: "dify", datasetId: "ds-1", apiKey: "secret" }),
    );
    expect(payload.api_key).toBe("secret");
    expect(payload.base_url).toBeNull();
  });

  it("builds a qdrant payload with text_field, field_map and required_metadata", () => {
    const payload = sourcePayloadFromForm(
      formWith({
        sourceType: "qdrant",
        qdrantUrl: "http://localhost:6333",
        collection: "kb",
        textField: "content",
        fieldMapText: '{"doc_id": ["document_id", "doc_id"]}',
        requiredMetadataText: "source, page",
      }),
    );
    expect(payload).toEqual({
      type: "qdrant",
      url: "http://localhost:6333",
      collection: "kb",
      text_field: "content",
      field_map: { doc_id: ["document_id", "doc_id"] },
      required_metadata: ["source", "page"],
    });
    expect(Object.keys(payload).sort()).toEqual([
      "collection",
      "field_map",
      "required_metadata",
      "text_field",
      "type",
      "url",
    ]);
  });

  it("falls back to empty field_map and required_metadata when advanced JSON is invalid", () => {
    const payload = sourcePayloadFromForm(
      formWith({
        sourceType: "qdrant",
        qdrantUrl: "http://localhost:6333",
        collection: "kb",
        fieldMapText: "{bad",
        requiredMetadataText: "a, b",
      }),
    );
    expect(payload.field_map).toEqual({});
    expect(payload.required_metadata).toEqual([]);
  });
});

describe("parseAdvanced", () => {
  it("keeps string[] values unchanged", () => {
    const result = parseAdvanced(
      formWith({ fieldMapText: '{"doc_id": ["document_id","doc_id"]}' }),
    );
    expect(result).toEqual({
      ok: true,
      fieldMap: { doc_id: ["document_id", "doc_id"] },
      requiredMetadata: [],
    });
  });

  it("normalizes a single string value into a one-element array", () => {
    const result = parseAdvanced(formWith({ fieldMapText: '{"title": "headline"}' }));
    expect(result).toEqual({
      ok: true,
      fieldMap: { title: ["headline"] },
      requiredMetadata: [],
    });
  });

  it("treats empty field_mapText as an empty object", () => {
    const result = parseAdvanced(
      formWith({ fieldMapText: "  ", requiredMetadataText: "a, b，c\nd" }),
    );
    expect(result).toEqual({
      ok: true,
      fieldMap: {},
      requiredMetadata: ["a", "b", "c", "d"],
    });
  });

  it("returns a Chinese error for invalid JSON", () => {
    const result = parseAdvanced(formWith({ fieldMapText: "{bad" }));
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error).toContain("field_map");
      expect(result.error).toContain("JSON");
    }
  });

  it("returns ok:false when the top-level JSON is an array", () => {
    const result = parseAdvanced(formWith({ fieldMapText: '["a"]' }));
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error).toContain("field_map");
    }
  });

  it("returns ok:false for null top-level JSON", () => {
    expect(parseAdvanced(formWith({ fieldMapText: "null" })).ok).toBe(false);
  });

  it("returns ok:false and names the key when a value has an invalid type", () => {
    const result = parseAdvanced(formWith({ fieldMapText: '{"doc_id": 42}' }));
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error).toContain("doc_id");
    }
  });

  it("returns ok:false when an array contains non-strings", () => {
    const result = parseAdvanced(formWith({ fieldMapText: '{"doc_id": ["a", 1]}' }));
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.error).toContain("doc_id");
    }
  });
});

describe("runRequestFromForm", () => {
  it("maps an empty failUnder to null and uses default limits", () => {
    const req = runRequestFromForm(
      formWith({ sourceType: "files", rootPath: "D:\\docs", failUnder: "" }),
    );
    expect(req).toEqual({
      source: { type: "files", path: "D:\\docs" },
      judge: null,
      thresholds: {
        fail_under: null,
        fail_on: "critical",
        fail_on_unverified: false,
      },
      max_candidates: 200,
      judge_max_pairs: 100,
    });
  });

  it("parses failUnder 80 to the number 80", () => {
    const req = runRequestFromForm(formWith({ failUnder: " 80 " }));
    expect(req.thresholds?.fail_under).toBe(80);
  });

  it("maps judgeModel to a judge payload and empty to null", () => {
    expect(
      runRequestFromForm(formWith({ judgeModel: "qwen3:4b" })).judge,
    ).toEqual({ model: "qwen3:4b" });
    expect(runRequestFromForm(formWith({ judgeModel: "" })).judge).toBeNull();
  });

  it("passes failOn and failOnUnverified through", () => {
    const req = runRequestFromForm(
      formWith({ failOn: "major", failOnUnverified: true, failUnder: "80" }),
    );
    expect(req.thresholds).toEqual({
      fail_under: 80,
      fail_on: "major",
      fail_on_unverified: true,
    });
  });
});

describe("enterSubdir", () => {
  it("enters a subdirectory from the current path", () => {
    expect(enterSubdir(".", "a")).toBe("a");
    expect(enterSubdir("", "a")).toBe("a");
    expect(enterSubdir("a", "b")).toBe("a/b");
    expect(enterSubdir("a/", "b")).toBe("a/b");
  });
});

describe("filterJudgeModels", () => {
  it("removes embedding models and keeps chat models", () => {
    expect(
      filterJudgeModels([
        "bge-m3:latest",
        "qwen3:4b",
        "nomic-embed-text:latest",
        "qwen2.5-coder:7b",
        "mxbai-embed-large",
        "bge-reranker-v2-m3",
      ]),
    ).toEqual(["qwen3:4b", "qwen2.5-coder:7b"]);
  });

  it("keeps names that merely contain similar letters", () => {
    expect(filterJudgeModels(["gemma3:4b", "llama3.1:8b", "phi4:14b"])).toEqual([
      "gemma3:4b",
      "llama3.1:8b",
      "phi4:14b",
    ]);
  });
});
