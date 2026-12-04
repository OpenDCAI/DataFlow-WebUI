# 由 agent 在案例 C1（电商商品）中自动生成并通过 register_operator 注册
# module_path = core_text/product_spec_extractor, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow import get_logger
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class ProductSpecExtractor(OperatorABC):
    """Extract capacity/size and color attributes from Chinese product titles."""

    CAPACITY_PATTERN = r"(?<![A-Za-z0-9.])(?:\d+(?:\.\d+)?)(?:\s*)(?:mAh|毫安时|毫安|L|l|ML|ml|mL|升|毫升|英寸|吋|寸|cm|CM|厘米|mm|MM|毫米)(?![A-Za-z])"
    COLORS = (
        "玫瑰金色", "香槟金色", "深空灰色", "星光色", "曜石黑", "天空蓝", "宝石蓝",
        "银灰色", "浅灰色", "深灰色", "咖啡色", "卡其色", "米白色", "藏青色",
        "银色", "黑色", "白色", "红色", "蓝色", "绿色", "黄色", "金色", "灰色",
        "紫色", "粉色", "橙色", "棕色", "青色", "米色", "透明色",
    )

    def __init__(self):
        super().__init__()
        self.logger = get_logger()

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "从商品标题中抽取容量/尺寸（capacity）与颜色（color）结构化字段。"
        if lang == "en":
            return "Extract structured capacity/size and color fields from product titles."
        return "Extract product capacity and color."

    def run(
        self,
        storage: DataFlowStorage,
        input_key: str = "title",
        capacity_output_key: str = "capacity",
        color_output_key: str = "color",
    ):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        if capacity_output_key in dataframe.columns or color_output_key in dataframe.columns:
            raise ValueError("Output columns already exist; choose unused output field names.")

        capacities = []
        colors = []
        for raw in dataframe[input_key].fillna("").astype(str):
            capacity_match = re.search(self.CAPACITY_PATTERN, raw, re.IGNORECASE)
            found_color = next((color for color in self.COLORS if color in raw), None)
            capacities.append(re.sub(r"\s+", "", capacity_match.group(0)).strip() if capacity_match else None)
            colors.append(found_color)

        dataframe[capacity_output_key] = capacities
        dataframe[color_output_key] = colors
        storage.write(dataframe)
        return [capacity_output_key, color_output_key]
