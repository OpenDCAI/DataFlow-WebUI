"""M1 checker: only a faithful de-identification passes, not a keyword-only stub."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import cases


def ideal_rows():
    return [{"id": row["id"], "record_masked": cases.med_expected(str(row["id"]))}
            for row in cases.MED_ROWS]


def test_faithful_masked_records_pass():
    ok, reason = cases.c_med(ideal_rows())
    assert ok, reason


def test_keyword_only_output_is_rejected():
    stub = [{"id": rid, "record_masked": kw} for rid, kw in
            (("1", "肺炎"), ("2", "胆囊"), ("3", "心房颤动"), ("4", "顺产"), ("5", "血糖"))]
    ok, reason = cases.c_med(stub)
    assert not ok
    assert "placeholder" in reason or "altered" in reason


def test_leaked_identifier_is_rejected():
    rows = ideal_rows()
    rows[0]["record_masked"] = rows[0]["record_masked"].replace("[住院号]", "ZY2023081234")
    ok, reason = cases.c_med(rows)
    assert not ok and "identifier still present" in reason


def test_unmasked_record_is_rejected():
    rows = [{"id": row["id"], "record_masked": row["record"]} for row in cases.MED_ROWS]
    ok, reason = cases.c_med(rows)
    assert not ok and "identifier still present" in reason


def test_truncated_record_is_rejected():
    rows = ideal_rows()
    rows[2]["record_masked"] = rows[2]["record_masked"][:20]
    ok, reason = cases.c_med(rows)
    assert not ok and "altered" in reason


def test_wrong_placeholder_label_is_rejected():
    rows = ideal_rows()
    rows[1]["record_masked"] = rows[1]["record_masked"].replace("[身份证号]", "[身份证]")
    ok, reason = cases.c_med(rows)
    assert not ok and "placeholder" in reason
