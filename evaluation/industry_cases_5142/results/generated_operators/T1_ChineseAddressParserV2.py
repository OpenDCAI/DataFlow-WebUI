# 由 agent 在案例 T1（交通物流）中自动生成并通过 register_operator 注册
# module_path = core_text/chinese_address_parser_v2, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class ChineseAddressParserV2(OperatorABC):
    """Parse Chinese mailing addresses into province, city and district columns."""

    MUNICIPALITIES = ("北京市", "上海市", "天津市", "重庆市")
    PROVINCE_PATTERN = (
        r"^(北京市|上海市|天津市|重庆市|"
        r"(?:河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|海南|四川|贵州|云南|陕西|甘肃|青海|台湾)省|"
        r"内蒙古自治区|广西壮族自治区|西藏自治区|宁夏回族自治区|新疆维吾尔自治区|香港特别行政区|澳门特别行政区)"
    )
    CITY_PATTERN = r"^(.{1,12}?(?:自治州|地区|盟|市))"
    DISTRICT_PATTERN = r"^(.{1,12}?(?:新区|矿区|林区|特区|园区|区|县|旗|市))"

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "解析中文收件地址，输出 province、city、district；直辖市的 province 和 city 相同。"
        if lang == "en":
            return "Parse Chinese addresses into province, city and district, duplicating municipalities in province and city."
        return "Parse Chinese addresses into three administrative levels."

    @classmethod
    def _parse(cls, value):
        text = "" if value is None else str(value).strip()
        province = city = district = ""
        match = re.match(cls.PROVINCE_PATTERN, text)
        if match:
            province = match.group(1)
            text = text[match.end():]
        if province in cls.MUNICIPALITIES:
            city = province
        else:
            match = re.match(cls.CITY_PATTERN, text)
            if match:
                city = match.group(1)
                text = text[match.end():]
        match = re.match(cls.DISTRICT_PATTERN, text)
        if match:
            district = match.group(1)
        return province, city, district

    def run(self, storage: DataFlowStorage, input_key: str = "address", output_key: str = "province"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        output_keys = (output_key, "city", "district")
        conflicts = [key for key in output_keys if key in dataframe.columns]
        if conflicts:
            raise ValueError(f"Output columns already exist: {', '.join(conflicts)}")
        parsed = dataframe[input_key].map(self._parse)
        dataframe[output_key] = parsed.map(lambda item: item[0])
        dataframe["city"] = parsed.map(lambda item: item[1])
        dataframe["district"] = parsed.map(lambda item: item[2])
        storage.write(dataframe)
        return list(output_keys)
