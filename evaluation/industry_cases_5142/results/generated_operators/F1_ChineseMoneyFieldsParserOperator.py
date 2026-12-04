# 由 agent 在案例 F1（金融研报）中自动生成并通过 register_operator 注册
# module_path = general_text/chinese_money_fields_parser, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re
from typing import Dict, Tuple

from dataflow import get_logger
from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class ChineseMoneyFieldsParserOperator(OperatorABC):
    """Parse the first Chinese monetary expression into three fixed output columns."""

    _DIGITS: Dict[str, int] = {
        "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
        "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    }
    _SMALL_UNITS: Dict[str, int] = {"十": 10, "百": 100, "千": 1000}
    _CURRENCY: Dict[str, str] = {
        "人民币": "CNY", "CNY": "CNY", "RMB": "CNY", "元": "CNY",
        "美元": "USD", "美金": "USD", "USD": "USD",
        "欧元": "EUR", "EUR": "EUR",
    }
    _PATTERN = (
        r"(?P<prefix>人民币|美元|美金|欧元|CNY|RMB|USD|EUR)?\s*"
        r"(?P<number>(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万亿点]+))\s*"
        r"(?P<scale>亿|万)?\s*"
        r"(?P<marker>元人民币|人民币|美元|美金|欧元|元|CNY|RMB|USD|EUR)"
    )

    def __init__(self):
        super().__init__()
        self.logger = get_logger()

    @staticmethod
    def get_desc(lang: str = "zh") -> str:
        if lang == "zh":
            return "解析中文研报文本金额，固定输出 amount_value、amount_unit、currency。"
        if lang == "en":
            return "Parse Chinese report money into amount_value, amount_unit, and currency."
        return "Parse Chinese monetary expressions into fixed structured columns."

    @classmethod
    def _integer_chinese(cls, text: str) -> int:
        total = 0
        section = 0
        number = 0
        for char in text:
            if char in cls._DIGITS:
                number = cls._DIGITS[char]
            elif char in cls._SMALL_UNITS:
                unit = cls._SMALL_UNITS[char]
                section += (number if number else 1) * unit
                number = 0
            elif char in ("万", "亿"):
                section += number
                number = 0
                total = (total + section) * (10000 if char == "万" else 100000000)
                section = 0
            else:
                raise ValueError(f"Unsupported Chinese numeral character: {char}")
        return total + section + number

    @classmethod
    def _number(cls, text: str) -> float:
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", text):
            return float(text.replace(",", ""))
        if "点" in text:
            integer, fraction = text.split("点", 1)
            if not fraction or any(ch not in cls._DIGITS for ch in fraction):
                raise ValueError(f"Invalid Chinese decimal: {text}")
            digits = "".join(str(cls._DIGITS[ch]) for ch in fraction)
            return float(f"{cls._integer_chinese(integer) if integer else 0}.{digits}")
        return float(cls._integer_chinese(text))

    @classmethod
    def _parse(cls, text: str) -> Tuple[float, str, str]:
        match = re.search(cls._PATTERN, text)
        if not match:
            raise ValueError(f"No supported monetary expression found: {text}")
        value = cls._number(match.group("number"))
        unit = match.group("scale") or "元"
        token = match.group("prefix") or match.group("marker")
        if token == "元人民币":
            token = "人民币"
        currency = cls._CURRENCY.get(token)
        if currency is None:
            raise ValueError(f"Unsupported currency marker: {token}")
        return value, unit, currency

    def run(self, storage: DataFlowStorage, input_key: str = "text"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        output_keys = ["amount_value", "amount_unit", "currency"]
        existing = [key for key in output_keys if key in dataframe.columns]
        if existing:
            raise ValueError(f"Output columns already exist: {existing}")
        parsed = [self._parse(str(value)) for value in dataframe[input_key].fillna("").tolist()]
        dataframe["amount_value"] = [float(item[0]) for item in parsed]
        dataframe["amount_unit"] = [item[1] for item in parsed]
        dataframe["currency"] = [item[2] for item in parsed]
        storage.write(dataframe)
        return output_keys
