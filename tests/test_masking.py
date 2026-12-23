"""PII masking: Aadhaar, PAN, GSTIN and Indian mobile numbers, without eating ids, dates or offsets."""
from __future__ import annotations

import json
import re

import pytest

from investigator import masking
from investigator.masking import PATTERNS

_TAG = re.compile(r"#[a-p]{32}\]")


def _plain(v):
    """Strip pseudonym tags so the label tests below read as before; tag behaviour is tested at the end."""
    if isinstance(v, str):
        return _TAG.sub("]", v)
    if isinstance(v, dict):
        return {_plain(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return type(v)(_plain(x) for x in v)
    return v


def mask(v):
    return _plain(masking.mask(v))


def mask_text(t):
    return _plain(masking.mask_text(t))


@pytest.mark.parametrize("raw", ["234567890123", "2345 6789 0123", "2345-6789-0123", "9876 5432 1098"])
def test_aadhaar_masked(raw):
    assert mask_text(f"kyc {raw} ok") == "kyc [AADHAAR] ok"


def test_aadhaar_mixed_separators_not_one_number():
    # 4-4-4 needs a consistent separator; a mixed one isn't an Aadhaar layout
    assert "[AADHAAR]" not in mask_text("2345 6789-0123")


def test_pan_masked():
    assert mask_text("PAN ABCDE1234F filed") == "PAN [PAN] filed"


def test_gstin_masked_whole():
    out = mask_text("shipper 29ABCDE1234F1Z5 Bengaluru")
    assert out == "shipper [GSTIN] Bengaluru"
    assert "[PAN]" not in out


@pytest.mark.parametrize("raw", ["+91 9876543210", "+919876543210", "+91-9876543210", "09876543210",
                                 "9876543210", "6123456789", "0091 9876543210"])
def test_mobile_masked(raw):
    assert mask_text(f"call {raw} now") == "call [MOBILE] now"


def test_ten_digits_not_starting_6_to_9_is_not_mobile():
    assert mask_text("ref 5876543210") == "ref 5876543210"


def test_nested_structures():
    value = {
        "consignee": {"mobile": "+91 9876543210", "kyc": ["2345 6789 0123", {"pan": "ABCDE1234F"}]},
        "shipper_gstin": "29ABCDE1234F1Z5",
        "rows": [("SHP261220000123", "9876543210")],
        "weight_kg": 12.5,
        "count": 9876543210,
        "events": 10000,
        "none": None,
        "notes": ["call 9876543210", {"ref": "ABCDE1234F"}],
    }
    out = mask(value)
    # PII-named keys are masked whole, whatever the value's shape (a list under "kyc" included)
    assert out["consignee"]["mobile"] == "[MASKED]"
    assert out["consignee"]["kyc"] == "[MASKED]"
    assert out["shipper_gstin"] == "[MASKED]"
    # other keys fall back to pattern masking, recursively
    assert out["notes"] == ["call [MOBILE]", {"ref": "[PAN]"}]
    assert out["rows"] == [("SHP261220000123", "[MOBILE]")]
    assert isinstance(out["rows"][0], tuple)
    # an int shaped like a mobile number is masked even under a neutral key; ordinary numbers aren't
    assert out["count"] == "[MOBILE]"
    assert out["weight_kg"] == 12.5 and out["events"] == 10000 and out["none"] is None
    # the input is not modified in place
    assert value["consignee"]["mobile"] == "+91 9876543210"


@pytest.mark.parametrize("text", ["run-20261220-0030", "EVT-20261220-000123", "SHP261220000123",
                                  "offset 6000", "2026-12-20", "600042", "PIN 600042 Chennai",
                                  "2026-12-20T05:29:59+05:30", "ingest offsets 6000-6299"])
def test_not_masked(text):
    assert mask_text(text) == text


def test_hero_report_has_no_unmasked_pii(hero_env):
    _, _, report = hero_env
    text = json.dumps(report)
    hits = {label: [m.group(0) for m in rx.finditer(text)][:3] for label, rx in PATTERNS if rx.search(text)}
    assert not hits, hits


def test_hero_evidence_log_has_no_unmasked_pii(hero_env):
    rt, incident_id, _ = hero_env
    text = (rt.root / "reports" / f"{incident_id}.evidence.jsonl").read_text()
    hits = {label: [m.group(0) for m in rx.finditer(text)][:3] for label, rx in PATTERNS if rx.search(text)}
    assert not hits, hits


# ---------------- structured PII (key-based and typed values) ----------------

@pytest.mark.parametrize("key", ["consignee_mobile", "Consignee-Mobile", "mobile", "PHONE", "phone_number",
                                 "contact_number", "shipper_gstin", "gstin", "gst", "pan", "pan_number",
                                 "aadhaar", "aadhar", "consignee_kyc", "kyc", "uid"])
@pytest.mark.parametrize("value", [9876543210, "9876543210", "98 76 54 32 10", 12345, "ABCDE1234F", 3.5,
                                   {"nested": "x"}, ["a", "b"]])
def test_pii_keys_masked_regardless_of_value(key, value):
    assert mask({key: value}) == {key: "[MASKED]"}


@pytest.mark.parametrize("key", ["mobile", "consignee_mobile", "pan"])
def test_pii_key_with_none_kept(key):
    assert mask({key: None}) == {key: None}


@pytest.mark.parametrize("key", ["event_id", "shipment_id", "pin_code", "consignee_city", "company", "span",
                                 "pandas", "panel", "gst_rate_note", "mobile_app_version_count"])
def test_non_pii_keys_untouched(key):
    assert mask({key: "SHP261220000123"}) == {key: "SHP261220000123"}


def test_sql_row_dicts_masked():
    rows = [{"event_id": "EVT-20261220-000123", "consignee_mobile": 9876543210, "shipper_gstin": "29ABCDE1234F1Z5",
             "consignee_kyc": "2345 6789 0123", "pin_code": 600042, "offset": 6000},
            {"event_id": "EVT-20261220-000124", "consignee_mobile": "98765 43210", "shipper_gstin": None,
             "consignee_kyc": 234567890123, "pin_code": "600042", "offset": 6001}]
    out = mask(rows)
    for r in out:
        assert r["consignee_mobile"] == "[MASKED]" and r["consignee_kyc"] == "[MASKED]"
    assert out[0]["shipper_gstin"] == "[MASKED]" and out[1]["shipper_gstin"] is None
    assert [r["pin_code"] for r in out] == [600042, "600042"] and [r["offset"] for r in out] == [6000, 6001]
    assert [r["event_id"] for r in out] == ["EVT-20261220-000123", "EVT-20261220-000124"]


def test_nested_lines_and_fields_masked():
    value = {"lines": [{"msg": "write", "fields": {"consignee_mobile": 9876543210, "phone": "+91 98765 43210",
                                                   "offset": 6000}},
                       "retry for 9876543210 at offset 6000"],
             "fields": [{"uid": 234567890123, "chunk": 3}]}
    out = mask(value)
    assert out["lines"][0]["fields"] == {"consignee_mobile": "[MASKED]", "phone": "[MASKED]", "offset": 6000}
    assert out["lines"][1] == "retry for [MOBILE] at offset 6000"
    assert out["fields"] == [{"uid": "[MASKED]", "chunk": 3}]
    text = json.dumps(out)
    assert "9876543210" not in text and "234567890123" not in text


@pytest.mark.parametrize("raw,label", [(9876543210, "[MOBILE]"), (6123456789, "[MOBILE]"), (919876543210, "[MOBILE]"),
                                       (234567890123, "[AADHAAR]"), (987654321012, "[AADHAAR]")])
def test_pii_shaped_ints_masked_without_key(raw, label):
    assert mask(raw) == label
    assert mask([raw]) == [label]
    assert mask({"value": raw}) == {"value": label}


def test_pii_shaped_floats_masked():
    assert mask(9876543210.0) == "[MOBILE]"
    assert mask(234567890123.0) == "[AADHAAR]"


@pytest.mark.parametrize("n", [600042, 6000, 3600, 20261220, 5876543210, 123456789012, 12.5, 0, -9876543210,
                               1734652800, 1734652800000, True, False])
def test_ordinary_numbers_not_masked(n):
    assert mask(n) == n
    assert type(mask(n)) is type(n)


@pytest.mark.parametrize("raw", ["98765 43210", "98765-43210", "+91 98765 43210", "+91-98765-43210",
                                 "(+91) 9876543210", "+91 9876543210", "(+91) 98765 43210"])
def test_spaced_and_dotted_mobile_masked(raw):
    assert mask_text(f"call {raw} now") == "call [MOBILE] now"


def test_dotted_aadhaar_masked():
    assert mask_text("kyc 2345.6789.0123 ok") == "kyc [AADHAAR] ok"


@pytest.mark.parametrize("text", ["run-20261220-0030", "EVT-20261220-000123", "SHP261220000123", "600042",
                                  "2026-12-20", "2026-12-21T00:30:06+05:30", "offset 6000", "range 3600-4199",
                                  "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678",
                                  "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
                                  "7cc986f86b", "v1.2.3", "chunk 3 of 10", "12.5 kg", "1734652800",
                                  "2026.12.20", "10.0.0.12", "ts 2026-12-21 00:30:06.123"])
def test_more_not_masked(text):
    assert mask_text(text) == text


def test_mask_is_idempotent():
    value = {"consignee_mobile": 9876543210, "note": "call +91 98765 43210", "kyc": "2345.6789.0123",
             "rows": [{"phone": None, "gstin": "29ABCDE1234F1Z5"}]}
    once = masking.mask(value)
    assert masking.mask(once) == once


def test_dotted_ten_digits_is_a_decimal_not_a_mobile():
    # "." splits a decimal number; only space or hyphen split a mobile's 5-5 groups
    assert mask_text("ratio 98765.43210") == "ratio 98765.43210"


def test_decimal_values_masked():
    from decimal import Decimal
    assert mask(Decimal("9876543210")) == "[MOBILE]"
    assert mask({"value": Decimal("234567890123")}) == {"value": "[AADHAAR]"}
    assert mask(Decimal("12.50")) == Decimal("12.50")
    assert mask(Decimal("600042")) == Decimal("600042")


def test_credentials_and_emails_masked():
    assert mask_text("Authorization: Bearer " + "eyJhbGciOi." + "payload-sig") == "Authorization: [CREDENTIAL]"
    assert mask_text("retry with api_key=abc123secret ok") == "retry with [CREDENTIAL] ok"
    assert mask_text("PASSWORD: hunter2hunter") == "[CREDENTIAL]"
    assert mask_text("key sk-" + "x" * 32) == "key [CREDENTIAL]"
    assert mask_text("pat ghp_" + "a" * 36) == "pat [CREDENTIAL]"
    assert mask_text("contact ravi.k+ops@example.co.in today") == "contact [EMAIL] today"
    assert mask({"Email": "a@b.in", "api-key": 12345, "token": None}) == {"Email": "[MASKED]", "api-key": "[MASKED]",
                                                                          "token": None}


def test_credential_masking_leaves_ordinary_text_alone():
    for text in ["tokens used 1200", "secret sauce", "run-20261220-0030", "bearer of bad news",
                 "event_id e-000123 dest 600042"]:
        assert mask_text(text) == text
    once = masking.mask_text("Bearer abcdefgh12 and x@y.com")
    assert masking.mask_text(once) == once


def test_pseudonyms_keep_equality_and_inequality():
    masking.set_scope("INC-test-a")
    out = masking.mask_text("from 9876543210, again +91 98765 43210, other 9123456789")
    tags = re.findall(r"\[MOBILE#[a-p]{32}\]", out)
    assert len(tags) == 3 and tags[0] == tags[1] != tags[2]
    rows = masking.mask([{"consignee_mobile": 9876543210}, {"consignee_mobile": "9876543210"}, {"consignee_mobile": 1}])
    assert rows[0]["consignee_mobile"] == rows[1]["consignee_mobile"] != rows[2]["consignee_mobile"]
    assert "9876543210" not in json.dumps(rows) + out


def test_pseudonyms_do_not_link_across_scopes():
    masking.set_scope("INC-test-a")
    a = masking.mask_text("9876543210")
    masking.set_scope("INC-test-b")
    assert masking.mask_text("9876543210") != a


def test_pii_in_dict_keys_is_masked():
    out = masking.mask({"9876543210": 3, "ravi@example.com": 1})
    assert not any(re.search(r"\d{10}|@", k) for k in out)


def test_scope_reaches_langgraph_nodes():
    """The scope is set before graph.invoke; every node must see it, so tags agree across nodes."""
    from typing import TypedDict

    from langgraph.graph import END, StateGraph

    class S(TypedDict, total=False):
        a: str
        b: str

    g = StateGraph(S)
    g.add_node("one", lambda s: {"a": masking.mask_text("9876543210")})
    g.add_node("two", lambda s: {"b": masking.mask_text("9876543210")})
    g.set_entry_point("one")
    g.add_edge("one", "two")
    g.add_edge("two", END)
    masking.set_scope("INC-node-scope")
    here = masking.mask_text("9876543210")
    out = g.compile().invoke({})
    assert out["a"] == out["b"] == here


def test_tags_never_contain_digits():
    for i in range(300):
        masking.set_scope(f"INC-digits-{i}")
        tag = masking.mask_text("9876543210")
        assert not re.search(r"\d", tag.split("#", 1)[1]), tag
        assert masking.mask_text(tag) == tag
