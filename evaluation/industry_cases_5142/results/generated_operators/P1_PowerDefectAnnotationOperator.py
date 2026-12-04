# 由 agent 在案例 P1（能源电力）中自动生成并通过 register_operator 注册
# module_path = core_text/power_defect_annotation, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import json
import re

from dataflow import get_logger
from dataflow.core import LLMServingABC, OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class PowerDefectAnnotationOperator(OperatorABC):
    """Annotate power-inspection defect severity and device part."""

    def __init__(
        self,
        llm_serving: LLMServingABC,
        system_prompt: str = (
            "你是电力设备巡检缺陷标注专家。根据缺陷描述标注 defect_level 和 device_part。"
            "defect_level 只能是：一般、严重、危急。判定规则：不影响运行且可计划处理为一般；"
            "存在运行风险或需尽快处理为严重；随时可能造成事故、烧毁、停运或明确要求立即处理为危急。"
            "device_part 应是缺陷直接所在的设备部位，如套管、绝缘子、母线、冷却器外壳、机构箱加热器。"
            "只输出一个 JSON 对象，格式为 {\"defect_level\":\"一般\",\"device_part\":\"套管\"}，不要输出其他文字。"
        ),
    ):
        super().__init__()
        self.logger = get_logger()
        self.llm_serving = llm_serving
        self.system_prompt = system_prompt

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "电力巡检缺陷标注算子：从 defect 描述生成 defect_level（一般/严重/危急）和 device_part。"
        if lang == "en":
            return "Power defect annotation operator: labels severity and the affected device part from a defect description."
        return "Annotate power inspection defects."

    @staticmethod
    def _fallback(text: str):
        critical_terms = ("随时", "立即停电", "必须立即", "烧毁", "爆炸", "事故")
        serious_terms = ("尽快", "闪络风险", "拒动", "严重", "明显", "超温")
        if any(term in text for term in critical_terms):
            level = "危急"
        elif any(term in text for term in serious_terms):
            level = "严重"
        else:
            level = "一般"
        parts = (
            "机构箱加热器", "冷却器外壳", "套管", "绝缘子", "母线接头", "母线", "断路器",
            "变压器", "开关柜", "冷却器", "加热器", "电缆", "避雷器", "隔离开关"
        )
        part = next((item for item in parts if item in text), "其他部位")
        return level, part

    @staticmethod
    def _parse(raw: object, text: str):
        fallback_level, fallback_part = PowerDefectAnnotationOperator._fallback(text)
        content = str(raw or "").strip()
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.IGNORECASE)
        match = re.search(r"\{.*\}", content, flags=re.DOTALL)
        if match:
            try:
                obj = json.loads(match.group(0))
                level = str(obj.get("defect_level", "")).strip()
                part = str(obj.get("device_part", "")).strip()
                if level not in {"一般", "严重", "危急"}:
                    level = fallback_level
                if not part:
                    part = fallback_part
                return level, part
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        return fallback_level, fallback_part

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "defect",
        defect_level_key: str = "defect_level",
        device_part_key: str = "device_part",
    ):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        if defect_level_key in dataframe.columns or device_part_key in dataframe.columns:
            raise ValueError("Output columns already exist; choose unused output keys.")

        texts = dataframe[input_key].fillna("").astype(str).tolist()
        prompts = [f"缺陷描述：{text}" for text in texts]
        outputs = self.llm_serving.generate_from_input(
            user_inputs=prompts,
            system_prompt=self.system_prompt,
        )
        if isinstance(outputs, str):
            outputs = [outputs]
        if not isinstance(outputs, list):
            outputs = []
        outputs = outputs + [""] * max(0, len(texts) - len(outputs))

        levels = []
        parts = []
        for text, raw in zip(texts, outputs[:len(texts)]):
            level, part = self._parse(raw, text)
            levels.append(level)
            parts.append(part)
        dataframe[defect_level_key] = levels
        dataframe[device_part_key] = parts
        storage.write(dataframe)
        return [defect_level_key, device_part_key]
