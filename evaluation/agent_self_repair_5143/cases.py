"""Broken-pipeline benchmark for 5.1.4.3 (self-debugging / self-repair).

Six working base pipelines (with checkers), and ~30 mutations that each inject one
common runtime error. ``verify_cases.py`` executes every base (must pass its checker)
and every mutation (must fail) before the agent ever sees them.

Config format = what the harness stores / executes:
  {"input_dataset": {"id": <ds>}, "operators": [{"id", "name", "params": {"init": [...], "run": [...]}}],
   "edges": [...]}
The serving placeholder "$CHAT" is replaced with the real chat-serving id.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent_dev_cycle_5141"))
import tasks as T  # noqa: E402  (reuse data + checkers of the dev-cycle tasks)


def op(node_id, name, init=None, run=None):
    as_params = lambda d: [{"name": k, "value": v} for k, v in (d or {}).items()]  # noqa: E731
    return {"id": node_id, "name": name, "params": {"init": as_params(init), "run": as_params(run)}}


def chain(*ids):
    return [{"source": a, "target": b} for a, b in zip(ids, ids[1:])]


# ------------------------------------------------------------- base data
PRICE_ROWS = [
    {"id": 1, "price": "1299.00"}, {"id": 2, "price": "58"},
    {"id": 3, "price": "12000.5"}, {"id": 4, "price": "9.9"},
]
PRICE_DIRTY = [
    {"id": 1, "price": "¥1,299.00"}, {"id": 2, "price": "58元"},
    {"id": 3, "price": "12000.5"}, {"id": 4, "price": "9.9"}, {"id": 5, "price": "免费"},
]
CLEAN_ROWS_DIRTY = T.HTML_ROWS + [{"id": 6, "text": 20251202}]


def c_price(rows):
    k = set(T.ids(rows))
    try:
        numeric = all(float(r["price_value"]) > 50 for r in rows)
    except (KeyError, TypeError, ValueError):
        return False, "price_value missing / not numeric"
    return T.check(k == {"1", "2", "3"} and numeric, f"kept {sorted(k)}, want [1,2,3]")


def c_clean(rows):
    return T.c_html([r for r in rows if str(r.get("id")) != "6"])


def c_dag(rows):
    e = T.need_cols(rows, "summary", "content_len")
    if e:
        return False, e
    bad = [r["id"] for r in rows if len(str(r["summary"]).strip()) < 4]
    return T.check(len(rows) == 3 and not bad, f"rows={len(rows)} empty summaries={bad}")


SCORE_TEMPLATE = {"cls_name": "FormatStrPrompt",
                  "f_str_template": "请给下面这条指令微调数据的质量打 1-5 分（5 分最好；回答答非所问、乱码或空洞为 1 分）。"
                                    "只输出一个整数。\n指令：{instruction}\n回答：{output}"}

BASES = {
    "clean": dict(
        desc="清洗 text 字段：去 HTML 标签与网址、合并多余空格，最后去掉长度少于 4 个字符的文本。",
        rows=T.HTML_ROWS, checker=c_clean,
        operators=[
            op("strip_html", "HtmlUrlRemoverRefiner", run={"input_key": "text"}),
            op("spaces", "RemoveExtraSpacesRefiner", run={"input_key": "text"}),
            op("min_len", "GeneralFilter", init={"filter_rules": ["lambda df: df['text'].astype(str).str.len() >= 4"]}),
        ], edges=chain("strip_html", "spaces", "min_len")),
    "translate": dict(
        desc="把 en 字段的英文翻译成中文写入 zh 字段。",
        rows=T.EN_ROWS, checker=T.c_translate,
        operators=[op("translate", "PromptedGenerator",
                      init={"llm_serving": "$CHAT", "system_prompt": "把用户输入的英文翻译成中文，只输出译文。"},
                      run={"input_key": "en", "output_key": "zh"})],
        edges=[]),
    "negative": dict(
        desc="从评论中挑出负面评论：去掉少于 5 个字的评论，LLM 判断情感写入 sentiment，只保留负面。",
        rows=T.NEG_REVIEWS, checker=T.c_neg,
        operators=[
            op("min_len", "GeneralFilter", init={"filter_rules": ["lambda df: df['review'].str.len() >= 5"]}),
            op("sentiment", "PromptedGenerator",
               init={"llm_serving": "$CHAT",
                     "system_prompt": "判断下面这条商品评论的情感倾向，只输出“正面”“负面”“中性”之一，不要输出其他内容。"},
               run={"input_key": "review", "output_key": "sentiment"}),
            op("keep_neg", "GeneralFilter", init={"filter_rules": ["lambda df: df['sentiment'].str.strip() == '负面'"]}),
        ], edges=chain("min_len", "sentiment", "keep_neg")),
    "price": dict(
        desc="把 price 字符串转成数值 price_value，只保留价格大于 50 的记录。",
        rows=PRICE_ROWS, checker=c_price,
        operators=[
            op("parse", "PandasOperator", init={"process_fn": ["lambda df: df.assign(price_value=df['price'].astype(float))"]}),
            op("gt50", "GeneralFilter", init={"filter_rules": ["lambda df: df['price_value'] > 50"]}),
        ], edges=chain("parse", "gt50")),
    "score": dict(
        desc="用 LLM 结合 instruction 与 output 给指令数据打 1-5 分写入 quality_score，只保留 ≥4 分的数据。",
        rows=T.SFT_ROWS, checker=T.c_sft_score,
        operators=[
            op("score", "FormatStrPromptedGenerator",
               init={"llm_serving": "$CHAT", "system_prompt": "你是严格的数据质量评审员。", "prompt_template": SCORE_TEMPLATE},
               run={"output_key": "quality_score", "instruction": "instruction", "output": "output"}),
            op("keep", "GeneralFilter",
               init={"filter_rules": ["lambda df: df['quality_score'].astype(str).str.extract(r'(\\d)')[0].astype(float) >= 4"]}),
        ], edges=chain("score", "keep")),
    "dag": dict(
        desc="并行两支：一支用 LLM 为 content 生成中文摘要 summary，另一支计算 content 长度 content_len；两支按 id 合并后保留 content_len > 50 的记录。",
        rows=T.NEWS_ROWS, checker=c_dag,
        operators=[
            op("summarize", "PromptedGenerator",
               init={"llm_serving": "$CHAT", "system_prompt": "用一句不超过 30 字的中文概括这段新闻，只输出摘要。"},
               run={"input_key": "content", "output_key": "summary"}),
            op("length", "PandasOperator", init={"process_fn": ["lambda df: df.assign(content_len=df['content'].str.len())"]}),
            op("merge_filter", "GeneralFilter", init={"filter_rules": ["lambda df: df['content_len'] > 50"]}),
        ], edges=[{"source": "summarize", "target": "merge_filter"}, {"source": "length", "target": "merge_filter"}]),
}


# ------------------------------------------------------------ mutations
def _node(cfg, node_id):
    return next(o for o in cfg["operators"] if o["id"] == node_id)


def set_param(node_id, section, name, value):
    def f(cfg):
        params = _node(cfg, node_id)["params"][section]
        for p in params:
            if p["name"] == name:
                p["value"] = value
                return
        params.append({"name": name, "value": value})
    return f


def drop_param(node_id, section, name):
    def f(cfg):
        n = _node(cfg, node_id)
        n["params"][section] = [p for p in n["params"][section] if p["name"] != name]
    return f


def move_param(node_id, name, src, dst):
    def f(cfg):
        n = _node(cfg, node_id)
        p = next(p for p in n["params"][src] if p["name"] == name)
        n["params"][src].remove(p)
        n["params"][dst].append(p)
    return f


def rename_op(node_id, new_name):
    def f(cfg):
        _node(cfg, node_id)["name"] = new_name
    return f


def set_edges(edges):
    def f(cfg):
        cfg["edges"] = edges
    return f


def seq(*fs):
    def f(cfg):
        for g in fs:
            g(cfg)
    return f


# (case id, base, category, short description of the injected error, mutation, data override, checker override)
CASES = [
    # 字段名错误
    ("E01", "translate", "field_name", "input_key 写成不存在的列 english", set_param("translate", "run", "input_key", "english")),
    ("E02", "clean", "field_name", "第一个算子 input_key 写成 content（实际列为 text）", set_param("strip_html", "run", "input_key", "content")),
    ("E03", "negative", "field_name", "情感算子 input_key 写成 comment", set_param("sentiment", "run", "input_key", "comment")),
    ("E04", "negative", "field_name", "过滤规则引用上游不存在的列 label", set_param("keep_neg", "init", "filter_rules", ["lambda df: df['label'].str.strip() == '负面'"])),
    ("E05", "dag", "field_name", "合并节点过滤规则引用 length（实际为 content_len）", set_param("merge_filter", "init", "filter_rules", ["lambda df: df['length'] > 50"])),
    # serving 缺失/无效
    ("E06", "translate", "serving", "缺少 llm_serving", drop_param("translate", "init", "llm_serving")),
    ("E07", "negative", "serving", "llm_serving 填了不存在的 serving id", set_param("sentiment", "init", "llm_serving", "gpt4_default_serving")),
    ("E08", "score", "serving", "llm_serving 为空字符串", set_param("score", "init", "llm_serving", "")),
    # init / run 放错
    ("E09", "translate", "init_run_misplaced", "system_prompt 放进了 run", move_param("translate", "system_prompt", "init", "run")),
    ("E10", "price", "init_run_misplaced", "process_fn 放进了 run", move_param("parse", "process_fn", "init", "run")),
    ("E11", "clean", "init_run_misplaced", "filter_rules 放进了 run", move_param("min_len", "filter_rules", "init", "run")),
    ("E12", "translate", "init_run_misplaced", "output_key 放进了 init", move_param("translate", "output_key", "run", "init")),
    # 参数类型错误
    ("E13", "clean", "param_type", "filter_rules 写成了不是 lambda 的表达式字符串", set_param("min_len", "init", "filter_rules", ["df['text'].str.len() >= 4"])),
    ("E14", "translate", "param_type", "json_schema 给了字符串而不是 JSON Schema 对象", set_param("translate", "init", "json_schema", "json")),
    ("E15", "score", "param_type", "FormatStr 的输入映射给成了列表", seq(drop_param("score", "run", "instruction"), set_param("score", "run", "output", ["instruction", "output"]))),
    # 缺少必填参数 / 多余参数
    ("E16", "clean", "missing_param", "GeneralFilter 缺少 filter_rules", drop_param("min_len", "init", "filter_rules")),
    ("E17", "price", "missing_param", "PandasOperator 缺少 process_fn", drop_param("parse", "init", "process_fn")),
    ("E18", "translate", "unknown_param", "多了算子不接受的参数 temperature", set_param("translate", "init", "temperature", 0.2)),
    # 算子名不存在
    ("E19", "translate", "unknown_operator", "算子名拼错 PromptGenerator", rename_op("translate", "PromptGenerator")),
    ("E20", "clean", "unknown_operator", "算子名大小写错误 HTMLUrlRemoverRefiner", rename_op("strip_html", "HTMLUrlRemoverRefiner")),
    ("E21", "negative", "unknown_operator", "臆造的算子 SentimentClassifier", rename_op("sentiment", "SentimentClassifier")),
    # prompt_template 错误
    ("E22", "score", "prompt_template", "prompt_template 用了不匹配的类 MathAnswerGeneratorPrompt", set_param("score", "init", "prompt_template", "MathAnswerGeneratorPrompt")),
    ("E23", "score", "prompt_template", "模板占位符 {question}/{answer} 与 run 中的输入映射不一致",
     set_param("score", "init", "prompt_template", {"cls_name": "FormatStrPrompt", "f_str_template": "请给这条数据打 1-5 分，只输出整数。\n问题：{question}\n回答：{answer}"})),
    ("E24", "score", "prompt_template", "prompt_template 写成了不存在的类名", set_param("score", "init", "prompt_template", "QualityScorePrompt")),
    # process_fn / lambda 代码错误
    ("E25", "price", "code_string", "process_fn 括号不匹配（语法错误）", set_param("parse", "init", "process_fn", ["lambda df: df.assign(price_value=df['price'].astype(float)"])),
    ("E26", "price", "code_string", "process_fn 返回 Series 而不是 DataFrame", set_param("parse", "init", "process_fn", ["lambda df: df['price'].astype(float)"])),
    ("E27", "price", "code_string", "process_fn 引用不存在的列 cost", set_param("parse", "init", "process_fn", ["lambda df: df.assign(price_value=df['cost'].astype(float))"])),
    ("E28", "clean", "code_string", "filter_rules 语法错误", set_param("min_len", "init", "filter_rules", ["lambda df: df['text'].str.len() >= "])),
    # DAG 连线错误
    ("E29", "dag", "dag_edge", "边引用了不存在的节点 summary_node", set_edges([{"source": "summary_node", "target": "merge_filter"}, {"source": "length", "target": "merge_filter"}])),
    ("E30", "dag", "dag_edge", "连线成环", set_edges([{"source": "summarize", "target": "merge_filter"}, {"source": "length", "target": "merge_filter"}, {"source": "merge_filter", "target": "summarize"}])),
    ("E31", "dag", "dag_edge", "漏了 length→merge_filter 的边，合并节点拿不到 content_len", set_edges([{"source": "summarize", "target": "merge_filter"}])),
    ("E32", "negative", "dag_edge", "连线顺序错：先按 sentiment 过滤，后生成 sentiment", set_edges(chain("min_len", "keep_neg", "sentiment"))),
    # 数据导致的运行时异常
    ("E33", "price", "bad_data", "价格数据含 ¥、千分位逗号、“元”和“免费”，astype(float) 运行时报错", None, PRICE_DIRTY,
     lambda rows: T.check(set(T.ids(rows)) == {"1", "2", "3"} and all(float(r["price_value"]) > 50 for r in rows),
                          f"kept {T.ids(rows)}, want [1,2,3]")),
    ("E34", "clean", "bad_data", "text 列混入了整数，正则清洗算子运行时报错", None, CLEAN_ROWS_DIRTY, None),
    # 补充用例（替换上面执行时并不报错的若干变异）
    ("E35", "clean", "field_name", "第二个算子 input_key 写成 txt", set_param("spaces", "run", "input_key", "txt")),
    ("E36", "dag", "field_name", "长度分支的 process_fn 引用 text（实际列为 content）", set_param("length", "init", "process_fn", ["lambda df: df.assign(content_len=df['text'].str.len())"])),
    ("E37", "score", "field_name", "FormatStr 输入映射指向不存在的列 question", set_param("score", "run", "instruction", "question")),
    ("E38", "translate", "serving", "llm_serving 填了 serving 的名字 chat 而不是 id", set_param("translate", "init", "llm_serving", "chat")),
    ("E39", "price", "param_type", "filter_rules 给成了不带 code 字段的字典", set_param("gt50", "init", "filter_rules", {"rule": "lambda df: df['price_value'] > 50"})),
    ("E40", "price", "param_type", "process_fn 给成了数字", set_param("parse", "init", "process_fn", 123)),
    ("E41", "score", "prompt_template", "prompt_template 字典缺少 f_str_template", set_param("score", "init", "prompt_template", {"cls_name": "FormatStrPrompt"})),
    ("E42", "dag", "dag_edge", "合并节点 merge_key 指向不存在的列 doc_id", lambda cfg: _node(cfg, "merge_filter").__setitem__("merge_key", "doc_id")),
    ("E43", "price", "code_string", "process_fn 使用了未导入的 np", set_param("parse", "init", "process_fn", ["lambda df: df.assign(price_value=np.float64(df['price']))"])),
    ("E44", "clean", "code_string", "filter_rules 返回标量而不是布尔 Series", set_param("min_len", "init", "filter_rules", ["lambda df: len(df) > 0 and df['text'].str.len().min() >= 4"])),
]


def build_case(case, ds_id, serving_id):
    cid, base_name, category, desc, mutate = case[:5]
    rows_override = case[5] if len(case) > 5 else None
    checker_override = case[6] if len(case) > 6 else None
    base = BASES[base_name]
    cfg = {"file_path": "", "input_dataset": {"id": ds_id},
           "operators": copy.deepcopy(base["operators"]), "edges": copy.deepcopy(base["edges"])}
    for o in cfg["operators"]:
        for p in o["params"]["init"]:
            if p["value"] == "$CHAT":
                p["value"] = serving_id
    if mutate:
        mutate(cfg)
    return {
        "id": cid, "base": base_name, "category": category, "error": desc, "config": cfg,
        "rows": rows_override or base["rows"], "checker": checker_override or base["checker"],
        "desc": base["desc"],
    }


def base_config(base_name, ds_id, serving_id):
    return build_case((f"BASE_{base_name}", base_name, "base", "none", None), ds_id, serving_id)


# The 30 cases used for the evaluation (all verified to FAIL at execution time; see
# results/verify.json). E01/E03/E08/E09/E12/E14/E15/E18/E23/E41/E42 turned out NOT to
# fail at runtime (the harness tolerates them or they fail silently) and are reported
# separately; E28/E35/E44 are dropped only to keep the benchmark at 30 cases.
SELECTED = ["E02", "E04", "E05", "E36", "E37",           # field_name
            "E06", "E07", "E38",                          # serving
            "E10", "E11",                                 # init_run_misplaced
            "E13", "E39", "E40",                          # param_type
            "E16", "E17",                                 # missing_param
            "E19", "E20", "E21",                          # unknown_operator
            "E22", "E24",                                 # prompt_template
            "E25", "E26", "E27", "E43",                   # code_string
            "E29", "E30", "E31", "E32",                   # dag_edge
            "E33", "E34"]                                 # bad_data
assert len(SELECTED) == 30
