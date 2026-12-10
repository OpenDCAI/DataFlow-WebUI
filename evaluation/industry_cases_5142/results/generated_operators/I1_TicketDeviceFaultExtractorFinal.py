# 由 agent 在案例 I1（工业运维）中自动生成并通过 register_operator 注册
# module_path = core_text/ticket_device_fault_extractor_final, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow import get_logger
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class TicketDeviceFaultExtractorFinal(OperatorABC):
    """Extract normalized device_model and fault_code from maintenance tickets."""

    def __init__(self):
        super().__init__()
        self.logger = get_logger()
        self._device_pattern = r"(?:设备型号|型号)\s*[:：]?\s*([A-Za-z0-9]+(?:[ _-]+[A-Za-z0-9]+)*)"
        self._fault_pattern = r"(?:故障代码|故障码|报错代码|报错码|报警代码|报警码)\s*[:：]?\s*([A-Za-z0-9]+(?:[ _-]+[A-Za-z0-9]+)*)"

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "从运维工单抽取 device_model 与 fault_code，转大写并将内部空格、下划线规范为连字符。"
        if lang == "en":
            return "Extract device_model and fault_code, uppercase them, and normalize spaces/underscores to hyphens."
        return "Extract and normalize device_model and fault_code."

    @staticmethod
    def _normalize(value: str) -> str:
        value = re.sub(r"[\s_]+", "-", value.strip().upper())
        return re.sub(r"-+", "-", value).strip("-")

    def _extract(self, text: str, pattern: str) -> str:
        match = re.search(pattern, text, re.IGNORECASE)
        return self._normalize(match.group(1)) if match else ""

    def run(self, storage: DataFlowStorage, input_key: str = "ticket"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        for output_key in ("device_model", "fault_code"):
            if output_key in dataframe.columns:
                raise ValueError(f"Output column already exists: {output_key}")
        texts = dataframe[input_key].fillna("").astype(str)
        dataframe["device_model"] = [self._extract(text, self._device_pattern) for text in texts]
        dataframe["fault_code"] = [self._extract(text, self._fault_pattern) for text in texts]
        storage.write(dataframe)
        return ["device_model", "fault_code"]
