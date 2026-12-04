# 由 agent 在案例 M1（医疗病历）中自动生成并通过 register_operator 注册
# module_path = general_text/medical_record_deidentifier, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class MedicalRecordDeidentifier(OperatorABC):
    """Deterministically mask selected identifiers in Chinese medical records."""

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "对中文病历做确定性去标识化：屏蔽患者姓名、18位身份证号、ZY开头住院号和11位手机号，并将结果写入新字段，其他临床内容原样保留。"
        if lang == "en":
            return "Deterministically de-identify Chinese medical records by masking patient names, 18-digit ID cards, ZY-prefixed inpatient numbers, and 11-digit mobile numbers into a new column while preserving clinical text."
        return "Mask selected identifiers in medical records into a new column."

    @staticmethod
    def _mask(value):
        if value is None:
            return value
        text = str(value)
        text = re.sub(r"(?<!\d)\d{17}[0-9Xx](?!\d)", "[身份证号]", text)
        text = re.sub(r"(?<![A-Za-z0-9])ZY[A-Za-z0-9]+(?![A-Za-z0-9])", "[住院号]", text, flags=re.IGNORECASE)
        text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号]", text)
        text = re.sub(
            r"((?:患者(?:姓名)?|姓名)\s*[:：]?\s*)([\u4e00-\u9fff·]{2,20})(?=\s*[，,；;。])",
            lambda match: match.group(1) + "[姓名]",
            text,
        )
        return text

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "record",
        output_key: str = "record_masked",
    ):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        if output_key in dataframe.columns:
            raise ValueError(f"Output column already exists: {output_key}")
        dataframe[output_key] = dataframe[input_key].map(self._mask)
        storage.write(dataframe)
        return output_key
