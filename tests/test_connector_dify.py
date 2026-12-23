from datetime import date

import httpx
import pytest
import respx

from kblint.cli import _resolve_source
from kblint.config import ConfigError, KblintConfig, RuleOptions, SourceConfig
from kblint.connectors import DifyConnector, build_source
from kblint.connectors.base import ConnectorError, SourceConnector
from kblint.pipeline import run_check

BASE = "http://dify.test/v1"


def _envelope(data, *, page=1, has_more=False, total=None):
    return {
        "data": data,
        "has_more": has_more,
        "limit": 100,
        "page": page,
        "total": len(data) if total is None else total,
    }


def test_dify_fetch_paginates_documents_and_segments():
    requests = []
    doc_pages = {
        1: _envelope(
            [{"id": "doc-a", "name": "差旅制度", "updated_at": 1735689600, "position": 1}],
            page=1,
            has_more=True,
            total=2,
        ),
        2: _envelope(
            [{"id": "doc-b", "name": "报销制度", "updated_at": "2025-03-01T08:00:00Z"}],
            page=2,
            has_more=False,
            total=2,
        ),
    }
    seg_pages = {
        ("doc-a", 1): _envelope(
            [
                {
                    "id": "a-seg-1",
                    "document_id": "doc-a",
                    "content": "第一段内容",
                    "position": 10,
                    "updated_at": 1735776000,
                },
                {
                    "id": "a-seg-2",
                    "document_id": "doc-a",
                    "content": "第二段内容",
                    "position": 20,
                    "updated_at": 1735776000,
                },
            ],
            page=1,
            has_more=True,
            total=3,
        ),
        ("doc-a", 2): _envelope(
            [
                {
                    "id": "a-seg-3",
                    "document_id": "doc-a",
                    "content": "第三段内容",
                    "position": 30,
                    "updated_at": 1735776000,
                }
            ],
            page=2,
            has_more=False,
            total=3,
        ),
        ("doc-b", 1): _envelope(
            [
                {
                    "id": "b-seg-1",
                    "document_id": "doc-b",
                    "content": "乙文档第一段",
                    "position": 1,
                    "updated_at": "2025-03-01T08:00:00Z",
                },
                {
                    "id": "b-seg-2",
                    "document_id": "doc-b",
                    "content": "乙文档第二段",
                    "position": 2,
                    "updated_at": "2025-03-01T08:00:00Z",
                },
            ],
            page=1,
            has_more=False,
            total=2,
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert request.headers.get("authorization") == "Bearer test-key"
        assert request.url.params.get("limit") == "100"
        page = int(request.url.params["page"])
        path = request.url.path
        if path == "/v1/datasets/ds-1/documents":
            return httpx.Response(200, json=doc_pages[page])
        for doc_id in ("doc-a", "doc-b"):
            if path == f"/v1/datasets/ds-1/documents/{doc_id}/segments":
                return httpx.Response(200, json=seg_pages[(doc_id, page)])
        return httpx.Response(404, json={"message": "not found"})

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(side_effect=handler)
        docs = DifyConnector(BASE, "ds-1", "test-key").fetch()

    assert len(requests) == 5
    assert [int(r.url.params["page"]) for r in requests] == [1, 2, 1, 2, 1]
    assert all(r.headers.get("authorization") == "Bearer test-key" for r in requests)

    assert len(docs) == 2
    doc_a, doc_b = docs
    assert doc_a.id == "doc-a" and doc_a.title == "差旅制度"
    assert doc_a.text == "第一段内容\n第二段内容\n第三段内容"
    assert [c.id for c in doc_a.chunks] == ["a-seg-1", "a-seg-2", "a-seg-3"]
    assert [c.text for c in doc_a.chunks] == ["第一段内容", "第二段内容", "第三段内容"]
    assert [c.position for c in doc_a.chunks] == [0, 1, 2]
    assert all(
        c.document_id == "doc-a" and c.source == "doc-a" and c.title == "差旅制度"
        for c in doc_a.chunks
    )
    assert all(c.date == "2025-01-02" for c in doc_a.chunks)
    assert doc_a.metadata == {"date": "2025-01-01", "updated_at": "2025-01-01"}
    assert doc_a.available_fields == ["document_id", "title", "date"]

    assert doc_b.id == "doc-b" and doc_b.title == "报销制度"
    assert doc_b.text == "乙文档第一段\n乙文档第二段"
    assert [c.id for c in doc_b.chunks] == ["b-seg-1", "b-seg-2"]
    assert [c.position for c in doc_b.chunks] == [0, 1]
    assert all(c.date == "2025-03-01" for c in doc_b.chunks)
    assert doc_b.metadata == {"date": "2025-03-01", "updated_at": "2025-03-01"}
    assert doc_b.available_fields == ["document_id", "title", "date"]


def test_dify_date_formats_and_missing_title():
    doc_page = _envelope(
        [
            {"id": "d-epoch", "name": "E", "updated_at": 1735689600},
            {"id": "d-iso", "name": "I", "updated_at": "2025-02-03T10:20:30Z"},
            {"id": "d-none", "updated_at": None},
            {"id": "d-missing"},
        ],
        total=4,
    )
    segments = {
        "d-epoch": [{"id": "s1", "content": "a", "updated_at": 1735689600.5}],
        "d-iso": [{"id": "s2", "content": "b", "updated_at": "2025-02-03T10:20:30Z"}],
        "d-none": [{"id": "s3", "content": "c", "updated_at": None}],
        "d-missing": [{"id": "s4", "content": "d"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/datasets/ds/documents":
            return httpx.Response(200, json=doc_page)
        for doc_id, items in segments.items():
            if path == f"/v1/datasets/ds/documents/{doc_id}/segments":
                data = [{"document_id": doc_id, **item} for item in items]
                return httpx.Response(200, json=_envelope(data))
        return httpx.Response(404)

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(side_effect=handler)
        docs = DifyConnector(BASE, "ds", "k").fetch()

    assert [d.metadata.get("updated_at") for d in docs] == [
        "2025-01-01",
        "2025-02-03",
        None,
        None,
    ]
    assert docs[2].metadata == {} and docs[3].metadata == {}
    assert docs[2].title is None and docs[3].title is None
    assert [d.chunks[0].date for d in docs] == ["2025-01-01", "2025-02-03", None, None]
    assert all(c.title is None for d in docs[2:] for c in d.chunks)


def test_dify_401_raises_without_key_in_message():
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            return_value=httpx.Response(
                401, json={"code": "unauthorized", "message": "Access token is invalid"}
            )
        )
        with pytest.raises(ConnectorError) as excinfo:
            DifyConnector(BASE, "ds", "test-key").fetch()

    message = str(excinfo.value)
    assert "test-key" not in message
    assert "Authorization" not in message
    assert "401" in message


def test_dify_5xx_raises_connector_error():
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            return_value=httpx.Response(503, text="service unavailable")
        )
        with pytest.raises(ConnectorError) as excinfo:
            DifyConnector(BASE, "ds", "test-key").fetch()

    message = str(excinfo.value)
    assert "503" in message
    assert "test-key" not in message


def test_dify_connection_error_raises_without_key_in_message():
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(
            side_effect=httpx.ConnectError("connection refused")
        )
        with pytest.raises(ConnectorError) as excinfo:
            DifyConnector(BASE, "ds", "secret-key").fetch()

    message = str(excinfo.value)
    assert "secret-key" not in message
    assert "/v1/datasets/ds/documents" in message
    assert BASE in message
    assert "请确认 Dify 服务已启动" in message


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(200, text="not-json"), "JSON"),
        (httpx.Response(200, json={"has_more": False}), "data"),
        (httpx.Response(200, json={"data": {"id": "d"}, "has_more": False}), "data"),
        (httpx.Response(200, json={"data": [], "has_more": "no"}), "has_more"),
        (httpx.Response(200, json=[1, 2]), "JSON 对象"),
    ],
)
def test_dify_malformed_responses_raise_connector_error(response, match):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(return_value=response)
        with pytest.raises(ConnectorError, match=match):
            DifyConnector(BASE, "ds", "test-key").fetch()


def test_dify_has_more_with_empty_data_raises_without_looping():
    with respx.mock(assert_all_called=True) as mock:
        route = mock.route(host="dify.test").mock(
            return_value=httpx.Response(
                200, json={"data": [], "has_more": True, "limit": 100, "page": 1, "total": 0}
            )
        )
        with pytest.raises(ConnectorError, match="has_more"):
            DifyConnector(BASE, "ds", "test-key").fetch()

    assert route.call_count == 1


def test_dify_escapes_path_components():
    seen_paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.raw_path.decode("ascii").split("?")[0])
        if request.url.path.endswith("/documents"):
            return httpx.Response(200, json=_envelope([{"id": "doc/1", "name": "T"}]))
        return httpx.Response(
            200,
            json=_envelope([{"id": "seg 1", "content": "正文", "updated_at": 1735689600}]),
        )

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(side_effect=handler)
        docs = DifyConnector(BASE, "ds 1/x", "test-key").fetch()

    assert seen_paths == [
        "/v1/datasets/ds%201%2Fx/documents",
        "/v1/datasets/ds%201%2Fx/documents/doc%2F1/segments",
    ]
    assert len(docs) == 1 and docs[0].id == "doc/1"
    assert docs[0].chunks[0].document_id == "doc/1"
    assert docs[0].chunks[0].source == "doc/1"


def test_build_source_dify_defaults_label_and_protocol():
    connector = build_source(SourceConfig(type="dify", dataset_id="ds"), RuleOptions(), api_key="k")
    assert isinstance(connector, DifyConnector)
    assert isinstance(connector, SourceConnector)
    assert connector.label == "dify:ds"
    assert connector.base_url == "http://localhost/v1"

    custom = build_source(
        SourceConfig(type="dify", dataset_id="ds", base_url="http://dify.test/v1/"),
        RuleOptions(),
        api_key="k",
    )
    assert isinstance(custom, DifyConnector)
    assert custom.base_url == "http://dify.test/v1"


@pytest.mark.parametrize("api_key", [None, ""])
def test_build_source_dify_requires_api_key(api_key):
    with pytest.raises(ConnectorError) as excinfo:
        build_source(
            SourceConfig(type="dify", dataset_id="ds"), RuleOptions(), api_key=api_key
        )
    assert str(excinfo.value) == "dify 源需要 API key（--api-key 或环境变量 DIFY_API_KEY）"


def test_build_source_dify_requires_dataset_id():
    with pytest.raises(ConnectorError) as excinfo:
        build_source(SourceConfig(type="dify"), RuleOptions(), api_key="k")
    assert str(excinfo.value) == "dify 源需要 --dataset-id"


def test_cli_resolve_source_dify_needs_only_dataset_id():
    resolved = _resolve_source(KblintConfig(), "dify", None, "ds", None, None)
    assert resolved.type == "dify" and resolved.dataset_id == "ds"
    assert resolved.base_url is None
    connector = build_source(resolved, RuleOptions(), api_key="k")
    assert isinstance(connector, DifyConnector)
    assert connector.base_url == "http://localhost/v1"

    with pytest.raises(ConfigError, match="--dataset-id"):
        _resolve_source(KblintConfig(), "dify", None, None, None, None)


def test_dify_old_document_date_reaches_stale_age_rule():
    """端到端：dify 文档的 updated_at 写入 metadata["date"]，可触发 KB-STA-001。"""
    old_epoch = 1546300800  # 2019-01-01T00:00:00Z
    doc_page = _envelope(
        [{"id": "old-doc", "name": "旧报销制度", "updated_at": old_epoch}],
        total=1,
    )
    seg_page = _envelope(
        [
            {
                "id": "old-seg-1",
                "document_id": "old-doc",
                "content": "旧版报销制度：住宿上限为 800 元每晚。",
                "position": 1,
                "updated_at": old_epoch,
            }
        ],
        total=1,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/datasets/ds-old/documents":
            return httpx.Response(200, json=doc_page)
        if request.url.path == "/v1/datasets/ds-old/documents/old-doc/segments":
            return httpx.Response(200, json=seg_page)
        return httpx.Response(404)

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="dify.test").mock(side_effect=handler)
        docs = DifyConnector(BASE, "ds-old", "test-key").fetch()

    assert docs[0].metadata["date"] == "2019-01-01"
    report = run_check(
        docs,
        KblintConfig(source=SourceConfig(type="dify", dataset_id="ds-old")),
        judge=None,
        source_label="dify:ds-old",
        now=date(2026, 12, 22),
    )
    stale = [
        issue
        for issue in report.issues
        if issue.rule_id == "KB-STA-001" and issue.document_id == "old-doc"
    ]
    assert len(stale) == 1
    assert stale[0].evidence["date"] == "2019-01-01"
    assert stale[0].evidence["age_days"] == (date(2026, 12, 22) - date(2019, 1, 1)).days
