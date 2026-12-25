import json

import httpx
import pytest
import respx

from kblint.config import RuleOptions, SourceConfig
from kblint.connectors import QdrantConnector, build_source
from kblint.connectors.base import ConnectorError, SourceConnector

BASE = "http://qdrant.test:6333"
SCROLL = f"{BASE}/collections/kb/points/scroll"
_UNSET = object()


def _scroll(points, next_offset=_UNSET):
    result = {"points": points}
    if next_offset is not _UNSET:
        result["next_page_offset"] = next_offset
    return httpx.Response(200, json={"status": "ok", "time": 0.001, "result": result})


def test_qdrant_scroll_pagination_and_field_map():
    requests = []
    page1 = _scroll(
        [
            {
                "id": 1,
                "payload": {
                    "doc_id": "d1",
                    "file_name": "差旅制度",
                    "updated_at": 1735689600,
                    "content": "第一块",
                    "page": 2,
                },
            },
            {
                "id": "uuid-2",
                "payload": {
                    "doc_id": "d2",
                    "file_name": "",
                    "updated_at": "2025-03-01",
                    "content": "乙块一",
                },
            },
        ],
        next_offset=42,
    )
    page2 = _scroll(
        [
            {"id": 3, "payload": {"doc_id": "d1", "file_name": "差旅制度", "content": "第二块"}},
            {
                "id": 4,
                "payload": {
                    "doc_id": "d2",
                    "file_name": "报销制度",
                    "updated_at": 1735689601,
                    "content": "乙块二",
                },
            },
        ],
        next_offset=None,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert str(request.url) == SCROLL
        body = json.loads(request.content)
        assert body["limit"] == 256 and body["with_payload"] is True
        if len(requests) == 1:
            assert "offset" not in body
            return page1
        assert body["offset"] == 42
        return page2

    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(side_effect=handler)
        connector = QdrantConnector(BASE, "kb", text_field="content")
        docs = connector.fetch()

    assert len(requests) == 2
    assert connector.skipped_points == 0
    assert [d.id for d in docs] == ["d1", "d2"]

    d1, d2 = docs
    assert d1.title == "差旅制度"
    assert d1.text == "第一块\n第二块"
    assert d1.metadata == {"title": "差旅制度", "date": "2025-01-01", "page": 2}
    assert d1.available_fields == ["document_id", "text"]
    assert [c.id for c in d1.chunks] == ["1", "3"]
    assert [c.position for c in d1.chunks] == [0, 1]
    assert [c.text for c in d1.chunks] == ["第一块", "第二块"]
    assert d1.chunks[0].document_id == "d1" and d1.chunks[0].title == "差旅制度"
    assert d1.chunks[0].page == 2 and d1.chunks[0].date == "2025-01-01"
    assert d1.chunks[0].metadata == {}
    assert d1.chunks[1].date is None

    assert d2.title == "报销制度"
    assert d2.text == "乙块一\n乙块二"
    assert d2.metadata == {"title": "报销制度", "date": "2025-03-01"}
    assert [c.id for c in d2.chunks] == ["uuid-2", "4"]
    assert [c.position for c in d2.chunks] == [0, 1]
    assert d2.chunks[0].date == "2025-03-01" and d2.chunks[0].title is None
    assert d2.chunks[1].date == "2025-01-01" and d2.chunks[1].title == "报销制度"


def test_qdrant_skips_points_without_text():
    response = _scroll(
        [
            {"id": 1, "payload": {"doc_id": "d1", "page_content": "有效文本"}},
            {"id": 2, "payload": {"doc_id": "d1", "page_content": "   "}},
            {"id": 3, "payload": {"doc_id": "d1"}},
            {"id": 4, "payload": {"doc_id": "d1", "page_content": 123}},
            {"id": 5, "payload": None},
            {"id": 6},
        ],
        next_offset=None,
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        connector = QdrantConnector(BASE, "kb")
        docs = connector.fetch()
        assert connector.skipped_points == 5
        docs_again = connector.fetch()
        assert connector.skipped_points == 5

    assert docs_again == docs
    assert [d.id for d in docs] == ["d1"]
    assert [c.id for c in docs[0].chunks] == ["1"]
    assert docs[0].text == "有效文本"


def test_qdrant_field_map_override_replaces_default_aliases():
    response = _scroll(
        [
            {"id": "p1", "payload": {"document_id": "d1", "title": "旧标题", "page_content": "一"}},
            {"id": "p2", "payload": {"document_id": "d1", "headline": "新标题", "page_content": "二"}},
        ]
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        [doc] = QdrantConnector(BASE, "kb", field_map={"title": ["headline"]}).fetch()

    assert doc.title == "新标题"
    assert doc.metadata == {"title": "新标题"}
    assert doc.chunks[0].title is None and doc.chunks[0].metadata == {}
    assert doc.chunks[1].title == "新标题"


def test_qdrant_lifecycle_metadata_and_required_metadata():
    response = _scroll(
        [
            {
                "id": "p1",
                "payload": {
                    "document_id": "d1",
                    "title": "手册",
                    "page_content": "第一块",
                    "expires": "2024-12-31",
                    "superseded_by": "d9",
                    "state": "draft",
                    "status": "ignored",
                },
            },
            {
                "id": "p2",
                "payload": {
                    "document_id": "d1",
                    "page_content": "第二块",
                    "valid_until": "2025-06-30",
                    "supersedes": "d8",
                    "review_by": "2025-01-15",
                    "effective": "2024-01-01",
                    "expires": "2099-01-01",
                },
            },
        ]
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        connector = QdrantConnector(
            BASE,
            "kb",
            field_map={"status": ["state"]},
            required_metadata=["title", "department"],
        )
        [doc] = connector.fetch()

    assert doc.available_fields == ["document_id", "text", "title", "department"]
    assert doc.title == "手册"
    assert doc.metadata == {
        "title": "手册",
        "expires": "2024-12-31",
        "valid_until": "2025-06-30",
        "supersedes": "d8",
        "superseded_by": "d9",
        "status": "draft",
        "review_by": "2025-01-15",
        "effective": "2024-01-01",
    }
    assert doc.chunks[0].metadata == {
        "expires": "2024-12-31",
        "superseded_by": "d9",
        "status": "draft",
    }
    assert doc.chunks[1].metadata == {
        "expires": "2099-01-01",
        "valid_until": "2025-06-30",
        "supersedes": "d8",
        "review_by": "2025-01-15",
        "effective": "2024-01-01",
    }


def test_qdrant_missing_document_id_falls_back_to_point_id():
    response = _scroll(
        [
            {"id": 1, "payload": {"title": "孤立文档", "page_content": "甲"}},
            {"id": 2, "payload": {"page_content": "乙"}},
        ]
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        docs = QdrantConnector(BASE, "kb").fetch()

    assert [doc.id for doc in docs] == ["1", "2"]
    first, second = docs
    assert first.title == "孤立文档"
    assert first.text == "甲"
    assert [c.document_id for c in first.chunks] == ["1"]
    assert second.text == "乙"
    assert [c.document_id for c in second.chunks] == ["2"]


def test_qdrant_custom_required_metadata_is_mapped_to_document_and_chunks():
    response = _scroll(
        [
            {
                "id": "p1",
                "payload": {
                    "document_id": "d1",
                    "page_content": "正文",
                    "department": "财务部",
                },
            }
        ]
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        [doc] = QdrantConnector(
            BASE, "kb", required_metadata=["department"]
        ).fetch()

    assert doc.available_fields == ["document_id", "text", "department"]
    assert doc.metadata["department"] == "财务部"
    assert doc.chunks[0].metadata["department"] == "财务部"


def test_qdrant_maps_all_canonical_fields_from_aliases():
    response = _scroll(
        [
            {
                "id": "p1",
                "payload": {
                    "doc_id": "d1",
                    "doc_title": "标题",
                    "source_path": "wiki/制度.md",
                    "last_updated": "2025-04-05",
                    "version": "v2",
                    "heading": "第一章",
                    "page_number": "7",
                    "page_content": "正文",
                },
            },
            {
                "id": "p2",
                "payload": {
                    "doc_id": "d1",
                    "url": "https://example.test/doc",
                    "page_content": "正文二",
                },
            },
        ]
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        [doc] = QdrantConnector(BASE, "kb").fetch()

    chunk1, chunk2 = doc.chunks
    assert doc.metadata == {
        "title": "标题",
        "source": "wiki/制度.md",
        "date": "2025-04-05",
        "version": "v2",
        "section": "第一章",
        "page": "7",
        "url": "https://example.test/doc",
    }
    assert chunk1.title == "标题"
    assert chunk1.source == "wiki/制度.md"
    assert chunk1.date == "2025-04-05"
    assert chunk1.version == "v2"
    assert chunk1.section == "第一章"
    assert chunk1.page == "7"
    assert chunk1.url is None
    assert chunk2.url == "https://example.test/doc"
    assert chunk2.source == "https://example.test/doc"


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(500, json={"status": {"error": "boom"}}), "500"),
        (httpx.Response(200, text="not-json"), "JSON"),
        (httpx.Response(200, json={"status": "ok"}), "result"),
        (httpx.Response(200, json={"result": {"points": "bad"}}), "points"),
    ],
)
def test_qdrant_bad_responses_raise_connector_error(response, match):
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        with pytest.raises(ConnectorError, match=match):
            QdrantConnector(BASE, "kb").fetch()


def test_qdrant_connection_error_raises_connector_error():
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(
            side_effect=httpx.ConnectError("connection refused")
        )
        with pytest.raises(ConnectorError) as excinfo:
            QdrantConnector(BASE, "kb").fetch()

    message = str(excinfo.value)
    assert "/collections/kb/points/scroll" in message
    assert BASE in message
    assert "请确认 Qdrant 服务已启动" in message


def test_qdrant_non_advancing_offset_raises():
    response = _scroll(
        [{"id": 1, "payload": {"doc_id": "d1", "page_content": "正文"}}], next_offset=42
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.route(host="qdrant.test").mock(return_value=response)
        with pytest.raises(ConnectorError, match="next_page_offset"):
            QdrantConnector(BASE, "kb").fetch()


def test_build_source_qdrant_passes_options_and_defaults():
    source = SourceConfig(
        type="qdrant",
        url="http://qdrant.test:6333/",
        collection="kb",
        text_field="content",
        field_map={"title": ["headline"]},
        required_metadata=["title"],
    )
    connector = build_source(source, RuleOptions())
    assert isinstance(connector, QdrantConnector)
    assert isinstance(connector, SourceConnector)
    assert connector.label == "qdrant:kb"
    assert connector.url == "http://qdrant.test:6333"
    assert connector.text_field == "content"
    assert connector.field_map == {"title": ["headline"]}
    assert connector.required_metadata == ["title"]
    assert connector.skipped_points == 0

    default_connector = build_source(
        SourceConfig(type="qdrant", url="http://qdrant.test:6333", collection="kb"),
        RuleOptions(),
    )
    assert isinstance(default_connector, QdrantConnector)
    assert default_connector.text_field == "page_content"
    assert default_connector.field_map == {}
    assert default_connector.required_metadata == []


@pytest.mark.parametrize(
    "source",
    [
        SourceConfig(type="qdrant", collection="kb"),
        SourceConfig(type="qdrant", url="http://qdrant.test:6333"),
    ],
)
def test_build_source_qdrant_requires_url_and_collection(source):
    with pytest.raises(ConnectorError) as excinfo:
        build_source(source, RuleOptions())
    assert str(excinfo.value) == "qdrant 源需要 --url 与 --collection"
