# 由 agent 在案例 G1（政务公文）中自动生成并通过 register_operator 注册
# module_path = core_text/doc_no_parser_v2, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow import get_logger
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class DocNoParserV2Operator(OperatorABC):
    """Parse Chinese official-document numbers into three fixed output columns."""

    def __init__(self):
        super().__init__()
        self.logger = get_logger()

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "解析公文文号并新增 agency_code、year、seq；output_key 用于向字段流声明首个输出列。"
        if lang == "en":
            return "Parse official-document numbers into agency_code, year, and seq; output_key declares the primary output for field-flow validation."
        return "Parse official-document numbers into structured fields."

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "doc_no",
        output_key: str = "agency_code",
    ):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        output_keys = [output_key, "year", "seq"]
        collisions = [key for key in output_keys if key in dataframe.columns]
        if collisions:
            raise ValueError(f"Output columns already exist: {collisions}")
        if len(set(output_keys)) != 3:
            raise ValueError("output_key must differ from year and seq")

        agencies = []
        years = []
        sequences = []
        invalid = []
        pattern = r"\s*(?P<agency_code>.+?)\s*[〔\[]\s*(?P<year>\d{4})\s*[〕\]]\s*(?P<seq>\d+)\s*号\s*"
        for index, value in dataframe[input_key].items():
            text = "" if value is None else str(value)
            match = re.fullmatch(pattern, text)
            if match is None or not match.group("agency_code").strip():
                invalid.append((index, text))
                continue
            agencies.append(match.group("agency_code").strip())
            years.append(int(match.group("year")))
            sequences.append(int(match.group("seq")))
        if invalid:
            raise ValueError(
                "Malformed official-document numbers; expected format like "
                f"国办发〔2023〕15号. Invalid rows (up to 5): {invalid[:5]}"
            )

        dataframe[output_key] = agencies
        dataframe["year"] = years
        dataframe["seq"] = sequences
        storage.write(dataframe)
        return output_keys
