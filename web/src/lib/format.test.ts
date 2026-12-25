import { describe, expect, it } from "vitest";

import type { Issue } from "../types";
import {
  filterIssues,
  formatDateTime,
  formatScore,
  formatShortDateTime,
  joinFsPath,
  parseFixQueue,
} from "./format";

function makeIssue(overrides: Partial<Issue>): Issue {
  return {
    id: "KB-DUP-001-001",
    rule_id: "dup-001",
    category: "duplicate",
    severity: "major",
    status: "confirmed",
    message: "重复",
    suggestion: "",
    action: "delete",
    chunk_ids: [],
    document_id: null,
    document_title: null,
    evidence: {},
    ...overrides,
  };
}

describe("filterIssues", () => {
  const issues = [
    makeIssue({
      id: "a",
      category: "duplicate",
      severity: "critical",
      status: "confirmed",
    }),
    makeIssue({
      id: "b",
      category: "chunking",
      severity: "major",
      status: "unverified",
    }),
    makeIssue({
      id: "c",
      category: "duplicate",
      severity: "major",
      status: "unverified",
    }),
  ];

  it("returns all issues when every filter is null", () => {
    const result = filterIssues(issues, {
      category: null,
      severity: null,
      status: null,
    });
    expect(result).toEqual(issues);
  });

  it("filters by category only", () => {
    const result = filterIssues(issues, {
      category: "duplicate",
      severity: null,
      status: null,
    });
    expect(result.map((i) => i.id)).toEqual(["a", "c"]);
  });

  it("filters by severity only", () => {
    const result = filterIssues(issues, {
      category: null,
      severity: "major",
      status: null,
    });
    expect(result.map((i) => i.id)).toEqual(["b", "c"]);
  });

  it("filters by status only", () => {
    const result = filterIssues(issues, {
      category: null,
      severity: null,
      status: "unverified",
    });
    expect(result.map((i) => i.id)).toEqual(["b", "c"]);
  });

  it("requires all non-null filters to match", () => {
    const result = filterIssues(issues, {
      category: "duplicate",
      severity: "major",
      status: "unverified",
    });
    expect(result.map((i) => i.id)).toEqual(["c"]);
  });

  it("returns empty array for empty input", () => {
    expect(
      filterIssues([], { category: null, severity: null, status: null }),
    ).toEqual([]);
  });
});

describe("parseFixQueue", () => {
  it("parses groups and items from the sample markdown", () => {
    const md = `# 修复队列

> 健康分 76 · 共 2 条问题

## 文档A
- [re-chunk] #KB-CHK-001-001 表被切开
- [delete] #KB-DUP-001-001 重复

## 未归属文档
- [review] #KB-CON-001-001 疑似矛盾
`;
    expect(parseFixQueue(md)).toEqual([
      {
        title: "文档A",
        items: [
          {
            action: "re-chunk",
            id: "KB-CHK-001-001",
            message: "表被切开",
          },
          { action: "delete", id: "KB-DUP-001-001", message: "重复" },
        ],
      },
      {
        title: "未归属文档",
        items: [
          {
            action: "review",
            id: "KB-CON-001-001",
            message: "疑似矛盾",
          },
        ],
      },
    ]);
  });

  it("keeps hash characters inside the message intact", () => {
    const md = `## 文档B
- [delete] #KB-DUP-002-001 C# 教程重复 # 注释
`;
    expect(parseFixQueue(md)).toEqual([
      {
        title: "文档B",
        items: [
          {
            action: "delete",
            id: "KB-DUP-002-001",
            message: "C# 教程重复 # 注释",
          },
        ],
      },
    ]);
  });

  it("keeps an item with an empty message", () => {
    const md = `## 文档C
- [delete] #KB-DUP-003-001
`;
    expect(parseFixQueue(md)).toEqual([
      {
        title: "文档C",
        items: [{ action: "delete", id: "KB-DUP-003-001", message: "" }],
      },
    ]);
    const mdNoSpace = `## 文档D
- [delete] #KB-DUP-004-001`;
    expect(parseFixQueue(mdNoSpace)).toEqual([
      {
        title: "文档D",
        items: [{ action: "delete", id: "KB-DUP-004-001", message: "" }],
      },
    ]);
  });

  it("ignores blank lines and returns empty array for empty input", () => {
    expect(parseFixQueue("")).toEqual([]);
    expect(parseFixQueue("\n\n# 修复队列\n\n> 摘要\n")).toEqual([]);
  });
});

describe("formatScore", () => {
  it("formats null and undefined as an em dash", () => {
    expect(formatScore(null)).toBe("—");
    expect(formatScore(undefined)).toBe("—");
  });

  it("formats zero as string zero", () => {
    expect(formatScore(0)).toBe("0");
  });

  it("formats a positive score", () => {
    expect(formatScore(88)).toBe("88");
  });
});

describe("formatDateTime", () => {
  it("formats local date and time with zero padding", () => {
    const iso = new Date(2026, 11, 22, 9, 5).toISOString();
    expect(formatDateTime(iso)).toBe("2026-12-22 09:05");
  });

  it("returns the input unchanged when unparseable", () => {
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });

  it("treats ISO timestamps without a timezone suffix as UTC", () => {
    const utc = new Date("2026-12-22T01:05:00Z");
    const local = `${utc.getFullYear()}-${String(utc.getMonth() + 1).padStart(2, "0")}-${String(utc.getDate()).padStart(2, "0")} ${String(utc.getHours()).padStart(2, "0")}:${String(utc.getMinutes()).padStart(2, "0")}`;
    expect(formatDateTime("2026-12-22T01:05:00")).toBe(local);
  });
});

describe("formatShortDateTime", () => {
  it("formats local month-day and time with zero padding", () => {
    const iso = new Date(2026, 0, 3, 23, 7).toISOString();
    expect(formatShortDateTime(iso)).toBe("01-03 23:07");
  });

  it("returns the input unchanged when unparseable", () => {
    expect(formatShortDateTime("not-a-date")).toBe("not-a-date");
  });
});

describe("joinFsPath", () => {
  it("returns the root itself when relative is a dot", () => {
    expect(joinFsPath("D:\\docs", ".")).toBe("D:\\docs");
  });

  it("strips leading ./ and joins with a forward slash", () => {
    const joined = joinFsPath("D:\\docs", "./kb/a");
    expect(joined.endsWith("/kb/a")).toBe(true);
    expect(joined).not.toContain("./");
  });

  it("strips trailing slash from root before joining", () => {
    expect(joinFsPath("/data/docs/", "sub")).toBe("/data/docs/sub");
  });

  it("returns the root when relative is empty", () => {
    expect(joinFsPath("/data/docs/", "")).toBe("/data/docs");
  });

  it("preserves a Windows drive root when relative is a dot", () => {
    expect(joinFsPath("C:\\", ".")).toBe("C:\\");
    expect(joinFsPath("C:/", ".")).toBe("C:/");
    expect(joinFsPath("C:\\", "")).toBe("C:\\");
  });

  it("joins relative children onto a Windows drive root without doubling separators", () => {
    expect(joinFsPath("C:\\", "kb")).toBe("C:/kb");
    expect(joinFsPath("C:/", "kb")).toBe("C:/kb");
  });
});
