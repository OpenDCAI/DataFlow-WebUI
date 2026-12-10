# 由 agent 在案例 L1（法律文书）中自动生成并通过 register_operator 注册
# module_path = core_text/chinese_law_article_normalizer, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class ChineseLawArticleNormalizer(OperatorABC):
    """Extract and normalize the first Chinese statutory citation in each text."""

    _PATTERN = r"《\s*([^》]+?)\s*》\s*第\s*([零〇○一二两三四五六七八九十百千万亿0-9]+)\s*条"
    _DIGITS = {"零": 0, "〇": 0, "○": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    _UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return "抽取首个中文法条引用，输出法律名称和阿拉伯数字整数条号。"
        if lang == "en":
            return "Extract the first Chinese statutory citation into a law name and integer article number."
        return "Normalize a Chinese law citation."

    @classmethod
    def _to_int(cls, value: str) -> int:
        value = value.strip()
        if value.isdigit():
            return int(value)
        if value and all(ch in cls._DIGITS for ch in value):
            return int("".join(str(cls._DIGITS[ch]) for ch in value))
        total = section = number = 0
        for ch in value:
            if ch in cls._DIGITS:
                number = cls._DIGITS[ch]
            else:
                unit = cls._UNITS[ch]
                if unit < 10000:
                    section += (number or 1) * unit
                else:
                    section += number
                    total += (section or 1) * unit
                    section = 0
                number = 0
        return total + section + number

    def run(self, storage: DataFlowStorage, input_key: str = "text", output_key: str = "law_name", output_meta_key: str = "article_no"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        if output_key in dataframe.columns or output_meta_key in dataframe.columns:
            raise ValueError("Output columns already exist.")
        names, numbers = [], []
        for raw in dataframe[input_key].tolist():
            match = re.search(self._PATTERN, "" if raw is None else str(raw))
            if match is None:
                names.append(None)
                numbers.append(None)
            else:
                names.append(match.group(1).strip())
                numbers.append(self._to_int(match.group(2)))
        dataframe[output_key] = names
        dataframe[output_meta_key] = numbers
        storage.write(dataframe)
        return [output_key, output_meta_key]
