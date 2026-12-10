# 由 agent 在案例 N1（传媒出版）中自动生成并通过 register_operator 注册
# module_path = core_text/chinese_relative_date_normalizer, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import calendar
import re
from datetime import datetime, timedelta

from dataflow import get_logger
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class ChineseRelativeDateNormalizer(OperatorABC):
    """Normalize common Chinese relative-date expressions against a publication date."""

    def __init__(self):
        super().__init__()
        self.logger = get_logger()

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "依据每行基准日期识别中文相对时间，并将绝对日期写入新字段；支持上周X、本月初、上月底/上个月底、N天前、昨天和今天。"
        if lang == "en":
            return "Normalize Chinese relative-date expressions against each row's base date into a new absolute-date column."
        return "Normalize Chinese relative dates to absolute dates."

    @staticmethod
    def _normalize(text: str, base_date: str) -> str:
        try:
            base = datetime.strptime(str(base_date).strip(), "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return ""
        content = "" if text is None else str(text)

        weekdays = {
            "一": 0, "二": 1, "三": 2, "四": 3,
            "五": 4, "六": 5, "日": 6, "天": 6,
        }
        match = re.search(r"上周([一二三四五六日天])", content)
        if match:
            current_monday = base - timedelta(days=base.weekday())
            target = current_monday - timedelta(days=7) + timedelta(days=weekdays[match.group(1)])
            return target.strftime("%Y-%m-%d")

        if "本月初" in content:
            return base.replace(day=1).strftime("%Y-%m-%d")

        if "上月底" in content or "上个月底" in content:
            first_this_month = base.replace(day=1)
            return (first_this_month - timedelta(days=1)).strftime("%Y-%m-%d")

        if "今天" in content or "今日" in content:
            return base.strftime("%Y-%m-%d")
        if "昨天" in content or "昨日" in content:
            return (base - timedelta(days=1)).strftime("%Y-%m-%d")
        if "前天" in content:
            return (base - timedelta(days=2)).strftime("%Y-%m-%d")

        match = re.search(r"(\d+)\s*天前", content)
        if match:
            return (base - timedelta(days=int(match.group(1)))).strftime("%Y-%m-%d")

        chinese_numbers = {
            "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        }
        match = re.search(r"([一二两三四五六七八九十])天前", content)
        if match:
            return (base - timedelta(days=chinese_numbers[match.group(1)])).strftime("%Y-%m-%d")
        return ""

    def run(
        self,
        storage: DataFlowStorage,
        text_key: str = "text",
        base_date_key: str = "pub_date",
        output_key: str = "normalized_date",
    ):
        dataframe = storage.read("dataframe")
        missing = [key for key in (text_key, base_date_key) if key not in dataframe.columns]
        if missing:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column(s): {', '.join(missing)}. Available columns: {available}")
        if output_key in dataframe.columns:
            raise ValueError(f"Output column already exists: {output_key}")

        dataframe[output_key] = [
            self._normalize(text, base)
            for text, base in zip(dataframe[text_key].tolist(), dataframe[base_date_key].tolist())
        ]
        storage.write(dataframe)
        return output_key
