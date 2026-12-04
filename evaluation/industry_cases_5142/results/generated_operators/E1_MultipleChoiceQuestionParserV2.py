# 由 agent 在案例 E1（教育题库）中自动生成并通过 register_operator 注册
# module_path = core_text/multiple_choice_question_parser_v2, extension_package = user_ops
# 本文件仅用于评审查看，未纳入算子仓代码
import re

from dataflow.core import OperatorABC
from dataflow.utils.registry import OPERATOR_REGISTRY
from dataflow.utils.storage import DataFlowStorage


@OPERATOR_REGISTRY.register()
class MultipleChoiceQuestionParserV2(OperatorABC):
    """Parse a combined multiple-choice question into fixed structured fields."""

    @staticmethod
    def get_desc(lang: str = "zh"):
        if lang == "zh":
            return "解析选择题整段文本，固定输出 stem、options（四元素数组）和 answer（答案字母）。"
        if lang == "en":
            return "Parse combined multiple-choice text into stem, four-item options, and answer fields."
        return "Parse multiple-choice question text into structured fields."

    @staticmethod
    def _parse(value):
        if value is None:
            raise ValueError("Question text cannot be null")
        text = str(value).strip()
        answer_match = re.search(r"答案\s*[：:]\s*([A-Da-d])\s*[。.]?\s*$", text)
        if not answer_match:
            raise ValueError("Missing trailing answer marker such as 答案：B")
        answer = answer_match.group(1).upper()
        body = text[:answer_match.start()].strip()
        markers = list(re.finditer(r"([A-Da-d])\s*[\.．、:：\)]\s*", body))
        if len(markers) != 4 or [m.group(1).upper() for m in markers] != ["A", "B", "C", "D"]:
            raise ValueError("Expected exactly four ordered option markers A/B/C/D")
        stem = body[:markers[0].start()].strip()
        options = []
        for index, marker in enumerate(markers):
            end = markers[index + 1].start() if index + 1 < len(markers) else len(body)
            option = body[marker.end():end].strip()
            if not option:
                raise ValueError(f"Option {marker.group(1).upper()} is empty")
            options.append(option)
        if not stem:
            raise ValueError("Question stem is empty")
        return stem, options, answer

    def run(self, storage: DataFlowStorage, input_key: str = "question"):
        dataframe = storage.read("dataframe")
        if input_key not in dataframe.columns:
            available = ", ".join(map(str, dataframe.columns.tolist())) or "<empty>"
            raise KeyError(f"Missing input column: {input_key}. Available columns: {available}")
        output_keys = ["stem", "options", "answer"]
        conflicts = [key for key in output_keys if key in dataframe.columns]
        if conflicts:
            raise ValueError(f"Output columns already exist: {conflicts}")
        parsed = [self._parse(value) for value in dataframe[input_key].tolist()]
        dataframe["stem"] = [item[0] for item in parsed]
        dataframe["options"] = [item[1] for item in parsed]
        dataframe["answer"] = [item[2] for item in parsed]
        storage.write(dataframe)
        return output_keys
