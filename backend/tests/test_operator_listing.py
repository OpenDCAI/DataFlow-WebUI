"""list_operators returns compact, self-describing results; get_operator_source reads code."""
import pytest

from app.api.v1.endpoints import operators as ops_endpoint
from app.services import operator_registry as reg


# --- summarisation ---------------------------------------------------------

def test_summary_strips_boilerplate_prefix_and_caps():
    assert reg.summarize_description(
        "该算子用于过滤单词数量不在指定范围内的文本记录，常用于识别不完整的表述。其余细节。", 200
    ) == "过滤单词数量不在指定范围内的文本记录，常用于识别不完整的表述。"
    long = "基于" + "很长的描述" * 100
    assert len(reg.summarize_description(long, 60)) <= 60


def test_summary_short_first_sentence_includes_the_next_one():
    text = "生成问答。基于输入文本生成问题和答案，供 SFT 训练。第三句不要。"
    summary = reg.summarize_description(text, 200)
    assert "生成问答。" in summary and "基于输入文本" in summary and "第三句" not in summary


def test_summary_of_empty_description_is_empty():
    assert reg.summarize_description("", 200) == ""
    assert reg.summarize_description(None, 200) == ""


# --- listing ---------------------------------------------------------------

def _op(name, category="core_text", desc="做某件事。"):
    return {"name": name, "type": {"level_1": category, "level_2": "generate"},
            "allowed_prompts": [], "description": desc}


def test_listing_puts_custom_operators_first_and_marks_source():
    ops = [_op("AlphaFilter", desc="过滤短文本。"), _op("MyCustomOp", desc="金额归一化。")]
    result = reg.build_operator_list(ops, category="core_text", custom={"MyCustomOp"})
    assert [o["name"] for o in result["operators"]] == ["MyCustomOp", "AlphaFilter"]
    assert [o["source"] for o in result["operators"]] == ["custom", "builtin"]
    assert result["operators"][0]["summary"] == "金额归一化。"
    assert "description" not in result["operators"][0]  # full text lives in the detail tool


def test_listing_query_filters_on_name_and_summary():
    ops = [_op("AmountNormalizer", desc="把中文金额换算成数值。"),
           _op("TextCleaner", desc="去掉 HTML 标签。"),
           _op("PriceParser", desc="解析价格字符串。")]
    by_summary = reg.build_operator_list(ops, category="core_text", query="金额")
    assert [o["name"] for o in by_summary["operators"]] == ["AmountNormalizer"]
    by_name = reg.build_operator_list(ops, category="core_text", query="price|cleaner")
    assert [o["name"] for o in by_name["operators"]] == ["PriceParser", "TextCleaner"]
    assert by_name["total"] == 3 and by_name["returned"] == 2


def test_listing_reports_truncation_and_hints_how_to_narrow():
    ops = [_op(f"Op{i:02d}", desc="某算子。") for i in range(5)]
    full = reg.build_operator_list(ops, category="core_text")
    assert full["truncated"] is False and full["returned"] == 5 and "get_operator_detail_by_name" in full["hint"]
    cut = reg.build_operator_list(ops, category="core_text", limit=2)
    assert cut["truncated"] is True and cut["returned"] == 2 and cut["total"] == 5
    assert "query" in cut["hint"] and "limit" in cut["hint"]


def test_listing_query_without_matches_says_so_instead_of_lying():
    ops = [_op("AlphaFilter")]
    result = reg.build_operator_list(ops, category="core_text", query="nonexistent")
    assert result["returned"] == 0 and result["truncated"] is False
    assert "no operator matched" in result["hint"].lower()


# --- endpoint contract -----------------------------------------------------

def test_endpoint_returns_the_documented_envelope(monkeypatch):
    monkeypatch.setattr(ops_endpoint.container, "operator_registry", type("R", (), {
        "get_op_list": staticmethod(lambda lang="zh": [_op("AmountNormalizer", desc="中文金额归一化。")]),
    })())
    monkeypatch.setattr(ops_endpoint, "custom_operator_names", lambda: set())
    body = ops_endpoint.list_operators(category="core_text", query="金额", limit=50)
    payload = body.data if hasattr(body, "data") else body["data"]
    assert payload["total"] == 1 and payload["operators"][0]["name"] == "AmountNormalizer"


# --- operator source -------------------------------------------------------

def test_operator_source_returns_the_implementation():
    name = "GeneralFilter"
    if reg.operator_class(name) is None:
        pytest.skip("GeneralFilter not installed")
    result = reg.operator_source(name)
    assert "class GeneralFilter" in result["source"]
    assert result["file"].endswith(".py") and result["truncated"] is False


def test_operator_source_caps_size_and_flags_it():
    name = "GeneralFilter"
    if reg.operator_class(name) is None:
        pytest.skip("GeneralFilter not installed")
    result = reg.operator_source(name, max_chars=120)
    assert len(result["source"]) == 120 and result["truncated"] is True


def test_operator_source_unknown_name_raises_lookup_error():
    with pytest.raises(LookupError):
        reg.operator_source("NoSuchOperatorXYZ")
