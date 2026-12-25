from datetime import date

from helpers import make_doc

from kblint.config import KblintConfig, RuleOptions
from kblint.models import Severity
from kblint.rules import ALL_RULES, run_deterministic_rules
from kblint.rules.sensitive import (
    SENSITIVE_RULES,
    find_sensitive_matches,
    luhn_valid,
    mask_sensitive,
    redact_sensitive,
    valid_id_card,
)

NOW = date(2026, 12, 22)

VALID_ID = "11010519491231002X"
MASKED_ID = "110***********002X"
VALID_CARD = "6222020200112233446"
INVALID_CARD = "6222020200112233445"
MASKED_CARD = "622************3446"

_ID_WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
_ID_CHECK_CHARS = "10X98765432"


def run(docs, **cfg_kw):
    cfg = KblintConfig(**cfg_kw)
    return run_deterministic_rules(docs, RuleOptions(), cfg, NOW)


def sen_issues(docs, rule_id=None, **cfg_kw):
    issues = [i for i in run(docs, **cfg_kw) if i.category == "sensitive"]
    if rule_id is not None:
        issues = [i for i in issues if i.rule_id == rule_id]
    return issues


def _checksum_digit(body: str) -> str:
    total = sum(int(ch) * w for ch, w in zip(body, _ID_WEIGHTS))
    return _ID_CHECK_CHARS[total % 11]


def _all_digit_valid_id_passing_luhn() -> str:
    """构造一个 18 位全数字、校验位合法且同时通过 Luhn 的身份证号。"""
    base = "110105194912310"
    for n in range(100):
        body = base + f"{n:02d}"
        check = _checksum_digit(body)
        if check != "X" and luhn_valid(body + check):
            return body + check
    raise AssertionError("no suitable all-digit id found")


def test_mask_sensitive_kinds_and_short():
    assert mask_sensitive("id_card", VALID_ID) == MASKED_ID
    assert mask_sensitive("bank_card", VALID_CARD) == MASKED_CARD
    assert mask_sensitive("phone", "13812345678") == "138****5678"
    assert mask_sensitive("email", "zhangsan@example.com") == "z***@example.com"
    assert mask_sensitive("email", "a@b.cn") == "a***@b.cn"

    for kind in ("id_card", "bank_card", "phone", "email"):
        for value in ("", "1", "1234567", "abc"):
            masked = mask_sensitive(kind, value)
            assert masked != value or value == ""
            assert "***" in masked or value == ""
    assert mask_sensitive("unknown", "13812345678") == "***"
    assert mask_sensitive("phone", "") == "***"
    assert mask_sensitive("email", "not-an-email") == "***"


def test_valid_id_card_and_luhn_validators():
    assert valid_id_card(VALID_ID)
    assert valid_id_card(VALID_ID.lower())
    assert not valid_id_card(VALID_ID[:-1] + "1")
    assert not valid_id_card(VALID_ID[:-1])
    assert not valid_id_card(VALID_ID + "0")
    assert not valid_id_card("11010519491231002A")
    assert not valid_id_card("")

    assert luhn_valid(VALID_CARD)
    assert not luhn_valid(INVALID_CARD)
    assert not luhn_valid("622202020011223344X")
    assert not luhn_valid("")
    assert not luhn_valid("6222 0202 0011 2233 446")


def test_valid_id_card_flagged_and_masked():
    issues = sen_issues([make_doc("id.md", [f"身份证号：{VALID_ID}"])], "KB-SEN-001")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.rule_id == "KB-SEN-001"
    assert issue.category == "sensitive"
    assert issue.severity is Severity.CRITICAL
    assert issue.action == "review"
    assert issue.chunk_ids == ["id.md#0"]
    assert issue.document_id == "id.md"
    assert issue.document_title == "id"
    assert issue.evidence == {
        "matches": [{"kind": "id_card", "masked": MASKED_ID}],
        "count": 1,
    }
    assert MASKED_ID in issue.message
    assert "身份证" in issue.message
    assert "脱敏" in issue.suggestion or "删除" in issue.suggestion
    dumped = issue.model_dump_json()
    assert VALID_ID not in dumped
    assert MASKED_ID in dumped


def test_invalid_id_checksum_not_flagged():
    bad = VALID_ID[:-1] + "1"
    assert not valid_id_card(bad)
    issues = sen_issues([make_doc("badid.md", [f"编号：{bad}"])], "KB-SEN-001")
    assert issues == []


def test_bank_card_luhn():
    assert len(VALID_CARD) == 19
    issues = sen_issues([make_doc("card.md", [f"卡号：{VALID_CARD}"])], "KB-SEN-002")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.rule_id == "KB-SEN-002"
    assert issue.category == "sensitive"
    assert issue.severity is Severity.CRITICAL
    assert issue.action == "review"
    assert issue.evidence == {
        "matches": [{"kind": "bank_card", "masked": MASKED_CARD}],
        "count": 1,
    }
    assert MASKED_CARD == "622" + "*" * 12 + "3446"
    assert MASKED_CARD in issue.message
    assert "银行卡" in issue.message
    dumped = issue.model_dump_json()
    assert VALID_CARD not in dumped
    assert MASKED_CARD in dumped

    bad_issues = sen_issues(
        [make_doc("badcard.md", [f"卡号：{INVALID_CARD}"])], "KB-SEN-002"
    )
    assert bad_issues == []


def test_phone_and_email():
    text = "联系电话 13812345678，邮箱 zhangsan@example.com"
    docs = [make_doc("contact.md", [text])]
    phone = sen_issues(docs, "KB-SEN-003")
    email = sen_issues(docs, "KB-SEN-004")
    assert len(phone) == 1
    assert len(email) == 1

    p = phone[0]
    assert p.severity is Severity.MAJOR
    assert p.action == "review"
    assert p.category == "sensitive"
    assert p.evidence == {
        "matches": [{"kind": "phone", "masked": "138****5678"}],
        "count": 1,
    }
    assert "138****5678" in p.message
    p_dump = p.model_dump_json()
    assert "13812345678" not in p_dump
    assert "138****5678" in p_dump

    e = email[0]
    assert e.severity is Severity.MAJOR
    assert e.action == "review"
    assert e.category == "sensitive"
    assert e.evidence == {
        "matches": [{"kind": "email", "masked": "z***@example.com"}],
        "count": 1,
    }
    assert "z***@example.com" in e.message
    e_dump = e.model_dump_json()
    assert "zhangsan@example.com" not in e_dump
    assert "z***@example.com" in e_dump


def test_18_digit_id_not_double_reported_as_bank_card():
    docs = [make_doc("idonly.md", [f"身份证：{VALID_ID}"])]
    assert len(sen_issues(docs, "KB-SEN-001")) == 1
    assert sen_issues(docs, "KB-SEN-002") == []


def test_all_digit_18_id_not_double_reported_as_bank_card():
    id_number = _all_digit_valid_id_passing_luhn()
    assert len(id_number) == 18 and id_number.isdigit()
    assert valid_id_card(id_number)
    assert luhn_valid(id_number)
    docs = [make_doc("id18.md", [f"身份证：{id_number}"])]
    id_issues = sen_issues(docs, "KB-SEN-001")
    assert len(id_issues) == 1
    assert id_issues[0].evidence["matches"] == [
        {"kind": "id_card", "masked": mask_sensitive("id_card", id_number)}
    ]
    assert id_number not in id_issues[0].model_dump_json()
    assert sen_issues(docs, "KB-SEN-002") == []


def test_all_digit_18_luhn_valid_invalid_id_reported_as_bank_card():
    number = "507893628649180660"
    assert luhn_valid(number)
    assert not valid_id_card(number)
    docs = [make_doc("card18.md", [f"卡号：{number}"])]
    assert sen_issues(docs, "KB-SEN-001") == []
    cards = sen_issues(docs, "KB-SEN-002")
    assert len(cards) == 1
    issue = cards[0]
    assert issue.evidence == {
        "matches": [{"kind": "bank_card", "masked": mask_sensitive("bank_card", number)}],
        "count": 1,
    }
    assert mask_sensitive("bank_card", number) in issue.message
    assert number not in issue.model_dump_json()


def test_phone_inside_longer_digits_not_flagged():
    docs = [
        make_doc(
            "long.md",
            [
                "编号 0138123456789，订单 138123456789，内嵌 9138123456780。",
            ],
        )
    ]
    assert sen_issues(docs, "KB-SEN-003") == []


def test_multiple_phones_one_issue_in_order():
    text = "电话一 13812345678，电话二 13987654321"
    issues = sen_issues([make_doc("phones.md", [text])], "KB-SEN-003")
    assert len(issues) == 1
    issue = issues[0]
    assert issue.evidence == {
        "matches": [
            {"kind": "phone", "masked": "138****5678"},
            {"kind": "phone", "masked": "139****4321"},
        ],
        "count": 2,
    }
    dumped = issue.model_dump_json()
    assert "13812345678" not in dumped
    assert "13987654321" not in dumped
    assert "138****5678" in issue.message
    assert "139****4321" in issue.message


def test_id_and_phone_in_same_chunk_two_issues():
    text = f"身份证 {VALID_ID}，手机 13812345678"
    docs = [make_doc("both.md", [text])]
    id_issues = sen_issues(docs, "KB-SEN-001")
    phone_issues = sen_issues(docs, "KB-SEN-003")
    assert len(id_issues) == 1
    assert len(phone_issues) == 1
    assert id_issues[0].id == "KB-SEN-001-001"
    assert phone_issues[0].id == "KB-SEN-003-001"


def test_sensitive_disable_and_severity_override():
    docs = [make_doc("id.md", [f"身份证号：{VALID_ID}"])]
    disabled = run(docs, disable=["KB-SEN-001"])
    assert [i for i in disabled if i.rule_id == "KB-SEN-001"] == []

    overridden = sen_issues(docs, "KB-SEN-001", severity={"KB-SEN-001": "major"})
    assert len(overridden) == 1
    assert overridden[0].severity is Severity.MAJOR


def test_sensitive_rules_registered():
    assert [spec.rule_id for spec in SENSITIVE_RULES] == [
        "KB-SEN-001",
        "KB-SEN-002",
        "KB-SEN-003",
        "KB-SEN-004",
    ]
    assert all(spec.category == "sensitive" for spec in SENSITIVE_RULES)
    by_id = {spec.rule_id: spec for spec in SENSITIVE_RULES}
    assert by_id["KB-SEN-001"].default_severity is Severity.CRITICAL
    assert by_id["KB-SEN-002"].default_severity is Severity.CRITICAL
    assert by_id["KB-SEN-003"].default_severity is Severity.MAJOR
    assert by_id["KB-SEN-004"].default_severity is Severity.MAJOR
    assert [s.rule_id for s in ALL_RULES if s.category == "sensitive"] == [
        "KB-SEN-001",
        "KB-SEN-002",
        "KB-SEN-003",
        "KB-SEN-004",
    ]
    docs = [make_doc("all.md", [VALID_ID, "13812345678", "a@b.cn", VALID_CARD])]
    actions = {i.action for i in run(docs) if i.category == "sensitive"}
    assert actions == {"review"}


def test_sensitive_rules_do_not_mutate_inputs():
    docs = [
        make_doc("id.md", [f"身份证：{VALID_ID} 手机：13812345678"]),
    ]
    before = [doc.model_dump() for doc in docs]
    sen_issues(docs)
    assert [doc.model_dump() for doc in docs] == before


def test_grouped_and_fullwidth_formats_are_detected_and_masked():
    grouped_card = "6222 0202 0011 2233 446"
    hyphen_card = "6222-0202-0011-2233-446"
    for card in (grouped_card, hyphen_card):
        issues = sen_issues([make_doc("card.md", [f"卡号：{card}"])], "KB-SEN-002")
        assert len(issues) == 1
        assert issues[0].evidence["matches"][0]["masked"] == MASKED_CARD
        assert card not in issues[0].model_dump_json()

    for phone in ("138-1234-5678", "138 1234 5678", "+86 13812345678"):
        issues = sen_issues([make_doc("phone.md", [f"电话：{phone}"])], "KB-SEN-003")
        assert len(issues) == 1
        assert issues[0].evidence["matches"][0]["masked"] == "138****5678"
        assert phone not in issues[0].model_dump_json()

    grouped_id = "110105 19491231 002X"
    id_issues = sen_issues([make_doc("id.md", [f"身份证：{grouped_id}"])], "KB-SEN-001")
    assert len(id_issues) == 1
    assert id_issues[0].evidence["matches"][0]["masked"] == MASKED_ID
    assert grouped_id not in id_issues[0].model_dump_json()

    fullwidth_email = "ｚｈａｎｇｓａｎ@ｅｘａｍｐｌｅ．ｃｏｍ"
    email_issues = sen_issues(
        [make_doc("mail.md", [f"邮箱：{fullwidth_email}"])], "KB-SEN-004"
    )
    assert len(email_issues) == 1
    assert email_issues[0].evidence["matches"][0]["masked"] == "z***@example.com"
    assert fullwidth_email not in email_issues[0].model_dump_json()


def test_order_number_is_not_reported_as_bank_card():
    text = f"订单号 {VALID_CARD} 已发货，流水号 {VALID_CARD} 已入账。"
    docs = [make_doc("order.md", [text])]
    assert sen_issues(docs, "KB-SEN-002") == []


def test_redact_sensitive_masks_all_kinds_in_place():
    text = (
        f"身份证 {VALID_ID}，银行卡 {VALID_CARD}，手机 138-1234-5678，"
        f"邮箱 ｚｈａｎｇｓａｎ@ｅｘａｍｐｌｅ．ｃｏｍ"
    )
    matches = find_sensitive_matches(text)
    assert [match.kind for match in matches] == ["id_card", "bank_card", "phone", "email"]
    redacted = redact_sensitive(text)
    for raw in (VALID_ID, VALID_CARD, "138-1234-5678", "ｚｈａｎｇｓａｎ@ｅｘａｍｐｌｅ．ｃｏｍ"):
        assert raw not in redacted
    assert MASKED_ID in redacted and MASKED_CARD in redacted
    assert "138****5678" in redacted and "z***@example.com" in redacted
    assert redact_sensitive("普通文本，没有敏感信息。") == "普通文本，没有敏感信息。"
