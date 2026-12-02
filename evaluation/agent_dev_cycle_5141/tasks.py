"""Natural-language development tasks for the 5.1.4.1 dev-cycle evaluation.

Each task: id, category, NL requirement (zh), tiny input rows, checker(rows)->(ok, reason).
Categories:
  rule   – 规则清洗/过滤（单步，非 LLM）
  llm    – 单步 LLM 生成/改写/分类
  combo  – 多步组合（2~3 个算子，字段流衔接）
  newop  – 需要新写算子并通过 register_operator 注册后使用
Checkers only look at the pipeline's final (sink) output rows.
"""
from __future__ import annotations

import re

CJK = re.compile(r"[一-鿿]")


THINK = re.compile(r"<think>.*?</think>\s*<answer>(.*?)</answer>", re.S)


def answer_text(s) -> str:
    """Strip the serving's reasoning wrapper.

    DataFlow's APILLMServing_request stores ``<think>{reasoning}</think><answer>{content}</answer>``
    when the gateway returns reasoning_content (happens intermittently even with
    reasoning_effort=none). Only the <answer> part is the model's output.
    """
    s = "" if s is None else str(s)
    m = THINK.search(s)
    return m.group(1).strip() if m else s


def cjk_ratio(s) -> float:
    s = answer_text(s)
    return len(CJK.findall(s)) / max(1, len(s.replace(" ", "")))


def ids(rows):
    return sorted(str(r.get("id")) for r in rows)


def need_cols(rows, *cols):
    for c in cols:
        if not rows or any(c not in r for r in rows):
            return f"missing column {c}"
    return None


def check(cond, reason):
    return (True, "ok") if cond else (False, reason)


# ------------------------------------------------------------------ data
SHORT_LONG = [
    {"id": 1, "content": "今天天气不错。"},
    {"id": 2, "content": "数据清洗是构建高质量训练语料的第一步，它决定了模型最终能学到什么样的知识。"},
    {"id": 3, "content": "好"},
    {"id": 4, "content": "大语言模型在代码生成、数学推理和多轮对话等任务上都取得了显著进展，但仍存在幻觉问题。"},
    {"id": 5, "content": "收到，谢谢！"},
    {"id": 6, "content": "在构建数据流水线时，应当先做规则过滤，再做模型打分，这样可以大幅降低调用成本。"},
    {"id": 7, "content": "城市更新需要兼顾历史街区保护与居民生活改善，规划部门正在征集公众意见与建议。"},
    {"id": 8, "content": "嗯嗯"},
]

HTML_ROWS = [
    {"id": 1, "text": "<p>欢迎访问我们的<b>官网</b>：https://www.example.com/index.html 获取更多信息。</p>"},
    {"id": 2, "text": "<div class=\"note\">报名请点击 http://signup.example.org/form?id=3 填写表单</div>"},
    {"id": 3, "text": "这是一段没有任何标记的普通文本。"},
    {"id": 4, "text": "<ul><li>第一条</li><li>第二条</li></ul> 详情见 https://docs.example.com"},
    {"id": 5, "text": "<span>价格</span>：<strong>99 元</strong>"},
]

DUP_ROWS = [
    {"id": 1, "text": "人工智能正在改变软件开发方式。"},
    {"id": 2, "text": "数据质量决定模型上限。"},
    {"id": 3, "text": "人工智能正在改变软件开发方式。"},
    {"id": 4, "text": "开源社区推动了技术普及。"},
    {"id": 5, "text": "数据质量决定模型上限。"},
    {"id": 6, "text": "人工智能正在改变软件开发方式。"},
    {"id": 7, "text": "评测需要可复现。"},
]

LANG_SCORE = [
    {"id": 1, "lang": "zh", "score": 4, "text": "高质量中文样本"},
    {"id": 2, "lang": "en", "score": 5, "text": "high quality english sample"},
    {"id": 3, "lang": "zh", "score": 2, "text": "低质量中文样本"},
    {"id": 4, "lang": "zh", "score": 3, "text": "中等质量中文样本"},
    {"id": 5, "lang": "ja", "score": 4, "text": "日本語のサンプル"},
    {"id": 6, "lang": "zh", "score": 5, "text": "优秀中文样本"},
]

EMOJI_ROWS = [
    {"id": 1, "text": "今天好开心😀😀  我们去   吃火锅吧🍲"},
    {"id": 2, "text": "项目上线啦🎉🎉🎉，大家辛苦了   👍"},
    {"id": 3, "text": "没有表情的句子，但是    有很多空格"},
    {"id": 4, "text": "🚀火箭发射成功！！  ✨"},
]

EN_ROWS = [
    {"id": 1, "en": "Data quality matters more than data quantity."},
    {"id": 2, "en": "The pipeline failed because a required field was missing."},
    {"id": 3, "en": "Please translate this sentence into Chinese."},
    {"id": 4, "en": "Large language models can write code, but they still make mistakes."},
]

NEWS_ROWS = [
    {"id": 1, "content": "市气象台今天发布暴雨黄色预警，预计未来24小时全市大部分地区将出现大到暴雨，局部地区伴有雷电和短时强降水。气象部门提醒市民减少外出，注意防范城市内涝和山洪等次生灾害。"},
    {"id": 2, "content": "某科技公司宣布推出新一代开源大模型，参数规模达到700亿，在多项中文评测基准上取得领先成绩。公司表示将开放模型权重，并提供配套的数据处理工具链，降低开发者使用门槛。"},
    {"id": 3, "content": "本市第十届马拉松赛于周日鸣枪开跑，来自全国各地的三万名跑者参赛。赛事组委会设置了二十个补给站和十个医疗点，全程交通管制将持续至下午两点。"},
]

REVIEW_ROWS = [
    {"id": 1, "review": "物流很快，包装完好，质量超出预期，非常满意！"},
    {"id": 2, "review": "用了两天就坏了，客服也不理人，太失望了。"},
    {"id": 3, "review": "东西收到了，和描述基本一致。"},
    {"id": 4, "review": "性价比很高，已经推荐给朋友了。"},
    {"id": 5, "review": "颜色和图片差很多，退货还要自己付运费，差评。"},
    {"id": 6, "review": "还行吧，没什么特别的感觉。"},
]
REVIEW_GOLD = {"1": "正面", "2": "负面", "3": "中性", "4": "正面", "5": "负面", "6": "中性"}

QA_ROWS = [
    {"id": 1, "question": "中国的首都是哪座城市？"},
    {"id": 2, "question": "水在标准大气压下的沸点是多少摄氏度？"},
    {"id": 3, "question": "《静夜思》的作者是谁？"},
    {"id": 4, "question": "一年有多少个月？"},
]
QA_GOLD = {"1": ["北京"], "2": ["100", "一百"], "3": ["李白"], "4": ["12", "十二"]}

CITY_ROWS = [
    {"id": 1, "text": "小王上周从成都出差回来，带了很多火锅底料。"},
    {"id": 2, "text": "今年的进博会依旧在上海举办，吸引了大量海外展商。"},
    {"id": 3, "text": "我们计划国庆假期去西安看兵马俑。"},
    {"id": 4, "text": "杭州的西湖在春天最美。"},
]
CITY_GOLD = {"1": "成都", "2": "上海", "3": "西安", "4": "杭州"}

SFT_ROWS = [
    {"id": 1, "instruction": "解释什么是过拟合。", "output": "过拟合是指模型在训练集上表现很好，但在未见过的测试数据上表现变差的现象，通常因为模型过于复杂或训练数据不足，记住了噪声而非规律。可以通过正则化、增加数据、早停等方法缓解。"},
    {"id": 2, "instruction": "写一句关于春天的诗句。", "output": "asdfgh qwerty 123"},
    {"id": 3, "instruction": "把“谢谢”翻译成英文。", "output": "Thank you."},
    {"id": 4, "instruction": "列出三种常见的排序算法。", "output": "不知道"},
    {"id": 5, "instruction": "1+1 等于几？", "output": "1+1 等于 2。"},
    {"id": 6, "instruction": "介绍一下 Python 的列表推导式。", "output": "。。。"},
]
SFT_GOOD, SFT_BAD = {"1", "3", "5"}, {"2", "4", "6"}

MIX_EN = [
    {"id": 1, "text": "OK."},
    {"id": 2, "text": "Clean data is the foundation of every reliable machine learning system."},
    {"id": 3, "text": "Thanks!"},
    {"id": 4, "text": "Our team released an open-source toolkit for building data pipelines."},
    {"id": 5, "text": "Yes"},
    {"id": 6, "text": "Evaluation results should always be reproducible by an independent reviewer."},
]

HTML_ARTICLES = [
    {"id": 1, "content": "<h1>光合作用</h1><p>光合作用是绿色植物利用光能，把二氧化碳和水转化为储存能量的有机物，并释放氧气的过程。它主要发生在叶绿体中。</p>"},
    {"id": 2, "content": "<div><p>长城是中国古代的军事防御工程，修筑历史可上溯到西周时期，现存的大部分为明长城，总长度超过两万公里。</p></div>"},
    {"id": 3, "content": "<p>Python 是一种解释型高级编程语言，由 Guido van Rossum 于 1991 年首次发布，以简洁易读的语法著称。</p>"},
]

NEG_REVIEWS = [
    {"id": 1, "review": "好"},
    {"id": 2, "review": "这款耳机音质清晰，佩戴舒适，续航也很长，非常推荐购买。"},
    {"id": 3, "review": "收到货发现屏幕有划痕，联系客服三天都没有回复，非常糟糕的购物体验。"},
    {"id": 4, "review": "差"},
    {"id": 5, "review": "衣服尺码偏小很多，面料也起球严重，洗一次就变形了，不会再买了。"},
    {"id": 6, "review": "包装精美，送朋友很有面子，下次还会回购。"},
]
NEG_GOLD = {"3", "5"}

ALPACA_ROWS = [
    {"id": 1, "instruction": "把下面的句子翻译成英文", "input": "我喜欢读书。", "output": "I like reading."},
    {"id": 2, "instruction": "给出一个水果的名字", "input": "", "output": "苹果"},
    {"id": 3, "instruction": "计算", "input": "3*4", "output": "12"},
]

PHONE_ROWS = [
    {"id": 1, "text": "请联系张经理，电话13812345678。"},
    {"id": 2, "text": "客服热线：15900001111，工作日 9 点到 18 点。"},
    {"id": 3, "text": "本条记录不含电话号码。"},
    {"id": 4, "text": "备用号码 18688889999 和 13700001234 均可。"},
]
PHONE_GOLD = {
    "1": "请联系张经理，电话138****5678。",
    "2": "客服热线：159****1111，工作日 9 点到 18 点。",
    "3": "本条记录不含电话号码。",
    "4": "备用号码 186****9999 和 137****1234 均可。",
}

COUNT_ROWS = [
    {"id": 1, "text": "Hello 世界"},
    {"id": 2, "text": "数据流水线 DataFlow 2026"},
    {"id": 3, "text": "no chinese here"},
    {"id": 4, "text": "中文，标点不算。"},
]
COUNT_GOLD = {"1": 2, "2": 5, "3": 0, "4": 6}

PRICE_ROWS = [
    {"id": 1, "price": "¥1,299.00"},
    {"id": 2, "price": "￥58"},
    {"id": 3, "price": "RMB 12,000.5"},
    {"id": 4, "price": "价格：9.9元"},
]
PRICE_GOLD = {"1": 1299.0, "2": 58.0, "3": 12000.5, "4": 9.9}

TAG_ROWS = [
    {"id": 1, "title": "Python 入门", "tags": ["编程", "Python", "入门"]},
    {"id": 2, "title": "深度学习", "tags": ["AI"]},
    {"id": 3, "title": "空标签", "tags": []},
]
TAG_GOLD = {"1": "编程、Python、入门", "2": "AI", "3": ""}


# -------------------------------------------------------------- checkers
def c_short(rows):
    return check(ids(rows) == ["2", "4", "6", "7"], f"kept ids {ids(rows)}, want [2,4,6,7]")


def c_html(rows):
    if len(rows) != 5:
        return False, f"row count {len(rows)} != 5"
    bad = [r["id"] for r in rows if re.search(r"<[^>]+>|https?://", str(r.get("text")))]
    keep = all(k in " ".join(str(r.get("text")) for r in rows) for k in ("官网", "第一条", "99"))
    return check(not bad and keep, f"tags/urls remain in {bad} or content lost")


def c_dup(rows):
    texts = [r.get("text") for r in rows]
    return check(len(texts) == 4 and len(set(texts)) == 4, f"{len(texts)} rows / {len(set(texts))} unique, want 4/4")


def c_lang(rows):
    return check(ids(rows) == ["1", "4", "6"], f"kept {ids(rows)}, want [1,4,6]")


EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def c_emoji(rows):
    if len(rows) != 4:
        return False, f"row count {len(rows)}"
    bad = [r["id"] for r in rows if EMOJI.search(str(r.get("text"))) or "  " in str(r.get("text"))]
    keep = "火锅" in " ".join(str(r.get("text")) for r in rows)
    return check(not bad and keep, f"emoji/multi-space remain in {bad}")


def c_translate(rows):
    e = need_cols(rows, "zh")
    if e:
        return False, e
    bad = [r["id"] for r in rows if cjk_ratio(r["zh"]) < 0.4]
    return check(len(rows) == 4 and not bad, f"rows={len(rows)} non-chinese={bad}")


def c_summary(rows):
    e = need_cols(rows, "summary")
    if e:
        return False, e
    bad = [r["id"] for r in rows if not (4 <= len(answer_text(r["summary"]).strip()) <= 40) or cjk_ratio(r["summary"]) < 0.5]
    return check(len(rows) == 3 and not bad, f"bad summaries {bad}")


def c_sentiment(rows):
    e = need_cols(rows, "sentiment")
    if e:
        return False, e
    labels = {str(r["id"]): answer_text(r["sentiment"]).strip() for r in rows}
    if any(v not in ("正面", "负面", "中性") for v in labels.values()):
        return False, f"labels outside set: {set(labels.values())}"
    acc = sum(labels.get(k) == v for k, v in REVIEW_GOLD.items()) / len(REVIEW_GOLD)
    return check(acc >= 0.8, f"acc={acc:.2f}")


def c_answer(rows):
    e = need_cols(rows, "answer")
    if e:
        return False, e
    hit = sum(any(g in answer_text(r["answer"]) for g in QA_GOLD[str(r["id"])]) for r in rows)
    return check(len(rows) == 4 and hit >= 3, f"rows={len(rows)} hit={hit}")


def c_city(rows):
    e = need_cols(rows, "city")
    if e:
        return False, e
    hit = sum(CITY_GOLD[str(r["id"])] in answer_text(r["city"]) and len(answer_text(r["city"])) <= 12 for r in rows)
    return check(len(rows) == 4 and hit == 4, f"hit={hit}/4")


def c_sft_score(rows):
    e = need_cols(rows, "quality_score")
    if e:
        return False, e
    k = set(ids(rows))
    try:
        ok_scores = all(float(answer_text(r["quality_score"])) >= 4 for r in rows)
    except (TypeError, ValueError):
        return False, "quality_score not numeric"
    return check(ok_scores and not (k & SFT_BAD) and len(k & SFT_GOOD) >= 2,
                 f"kept {sorted(k)}; must exclude {sorted(SFT_BAD)} and keep >=2 of {sorted(SFT_GOOD)}")


def c_filter_translate(rows):
    e = need_cols(rows, "text_zh")
    if e:
        return False, e
    bad = [r["id"] for r in rows if cjk_ratio(r["text_zh"]) < 0.4]
    return check(ids(rows) == ["2", "4", "6"] and not bad, f"kept {ids(rows)} non-zh={bad}")


def c_html_qa(rows):
    e = need_cols(rows, "question", "answer")
    if e:
        return False, e
    bad = [r["id"] for r in rows if len(answer_text(r["question"]).strip()) < 4 or len(answer_text(r["answer"]).strip()) < 1
           or re.search(r"<[^>]+>", str(r.get("content", "")))]
    return check(len(rows) == 3 and not bad, f"rows={len(rows)} bad={bad} (question/answer empty or html left in content)")


def c_neg(rows):
    k = set(ids(rows))
    return check(k == NEG_GOLD, f"kept {sorted(k)}, want {sorted(NEG_GOLD)}")


def c_alpaca(rows):
    e = need_cols(rows, "messages")
    if e:
        return False, e
    for r in rows:
        m = r["messages"]
        if not isinstance(m, list) or len(m) < 2:
            return False, f"id {r['id']}: messages not a list of >=2 turns"
        roles = [x.get("role") for x in m if isinstance(x, dict)]
        if "user" not in roles or "assistant" not in roles:
            return False, f"id {r['id']}: roles {roles}"
        if str(r["output"]) not in str(m[-1].get("content")):
            return False, f"id {r['id']}: assistant content mismatch"
    return check(len(rows) == 3, f"rows={len(rows)}")


def c_phone(rows):
    col = "text_masked" if rows and "text_masked" in rows[0] else None
    if not col:
        return False, "missing column text_masked"
    bad = [r["id"] for r in rows if r[col] != PHONE_GOLD[str(r["id"])]]
    return check(len(rows) == 4 and not bad, f"wrong ids {bad}")


def c_count(rows):
    e = need_cols(rows, "zh_char_count")
    if e:
        return False, e
    bad = [r["id"] for r in rows if r["zh_char_count"] != COUNT_GOLD[str(r["id"])]]
    return check(len(rows) == 4 and not bad, f"wrong ids {bad}")


def c_price(rows):
    e = need_cols(rows, "price_value")
    if e:
        return False, e
    bad = [r["id"] for r in rows if not isinstance(r["price_value"], (int, float))
           or abs(float(r["price_value"]) - PRICE_GOLD[str(r["id"])]) > 1e-6]
    return check(len(rows) == 4 and not bad, f"wrong ids {bad}")


def c_tags(rows):
    e = need_cols(rows, "tags_str")
    if e:
        return False, e
    bad = [r["id"] for r in rows if (r["tags_str"] or "") != TAG_GOLD[str(r["id"])]]
    return check(len(rows) == 3 and not bad, f"wrong ids {bad}")


NEWOP_NOTE = "这个逻辑请封装成一个新的可复用算子，通过 register_operator 注册到平台后，在 pipeline 中使用它。"

TASKS = [
    # ---- rule
    dict(id="R1", category="rule", rows=SHORT_LONG, checker=c_short,
         prompt="把 content 字段少于 20 个字的记录过滤掉，其余记录原样保留。"),
    dict(id="R2", category="rule", rows=HTML_ROWS, checker=c_html,
         prompt="清洗 text 字段：去掉其中的 HTML 标签和网址链接（直接在 text 字段上修改），保留正文文字，不要删除任何记录。"),
    dict(id="R3", category="rule", rows=DUP_ROWS, checker=c_dup,
         prompt="对数据按 text 字段做完全重复去重，每种文本只保留一条。"),
    dict(id="R4", category="rule", rows=LANG_SCORE, checker=c_lang,
         prompt="只保留 lang 为 zh 且 score 大于等于 3 的记录。"),
    dict(id="R5", category="rule", rows=EMOJI_ROWS, checker=c_emoji,
         prompt="清洗 text 字段：删除所有 emoji 表情，并把连续的多个空格合并成一个空格（直接修改 text 字段），不要删除记录。"),
    # ---- llm
    dict(id="L1", category="llm", rows=EN_ROWS, checker=c_translate,
         prompt="把 en 字段的英文翻译成中文，结果写到新字段 zh。"),
    dict(id="L2", category="llm", rows=NEWS_ROWS, checker=c_summary,
         prompt="为每条新闻（content 字段）生成一句不超过 30 个字的中文摘要，写入 summary 字段。"),
    dict(id="L3", category="llm", rows=REVIEW_ROWS, checker=c_sentiment,
         prompt="对 review 字段的用户评论做情感分类，结果写入 sentiment 字段，取值只能是“正面”“负面”“中性”三者之一（只输出这两个字，不要其他内容）。"),
    dict(id="L4", category="llm", rows=QA_ROWS, checker=c_answer,
         prompt="根据 question 字段的问题，用中文给出简短答案，写入 answer 字段。"),
    dict(id="L5", category="llm", rows=CITY_ROWS, checker=c_city,
         prompt="从 text 中抽取提到的城市名称，写入 city 字段（只要城市名本身，比如“北京”）。"),
    dict(id="L6", category="llm", rows=SFT_ROWS, checker=c_sft_score,
         prompt="这是一批指令微调数据（instruction / output）。请用大模型结合指令和回答两个字段给每条数据的质量打 1~5 分写入 quality_score 字段，并只保留 quality_score 大于等于 4 分的数据。"),
    # ---- combo
    dict(id="C1", category="combo", rows=MIX_EN, checker=c_filter_translate,
         prompt="先过滤掉 text 少于 20 个字符的记录，再把剩下记录的英文 text 翻译成中文，写入 text_zh 字段。"),
    dict(id="C2", category="combo", rows=HTML_ARTICLES, checker=c_html_qa,
         prompt="content 字段是带 HTML 标签的科普短文。先去掉 HTML 标签（直接修改 content），再根据正文为每条数据生成一个问题写入 question 字段，并生成该问题的答案写入 answer 字段。"),
    dict(id="C3", category="combo", rows=NEG_REVIEWS, checker=c_neg,
         prompt="从这批评论（review 字段）中挑出“负面评论”：先去掉少于 5 个字的评论，然后判断情感，最终只保留负面评论。"),
    dict(id="C4", category="combo", rows=ALPACA_ROWS, checker=c_alpaca,
         prompt="把这批 Alpaca 格式数据（instruction / input / output）转换为对话格式：生成 messages 字段，内容是 [{role: user, ...}, {role: assistant, ...}] 的列表，user 内容包含 instruction 和 input，assistant 内容是 output。"),
    # ---- newop
    dict(id="N1", category="newop", rows=PHONE_ROWS, checker=c_phone,
         prompt="对 text 中出现的 11 位手机号做脱敏：保留前 3 位和后 4 位，中间 4 位替换为 ****，结果写入新字段 text_masked（不含手机号的原样复制）。" + NEWOP_NOTE),
    dict(id="N2", category="newop", rows=COUNT_ROWS, checker=c_count,
         prompt="统计 text 字段中汉字（不含标点、字母、数字）的个数，写入整数字段 zh_char_count。" + NEWOP_NOTE),
    dict(id="N3", category="newop", rows=PRICE_ROWS, checker=c_price,
         prompt="price 字段是各种写法的价格字符串（如“¥1,299.00”“RMB 12,000.5”“价格：9.9元”），把它解析成数值（浮点数）写入 price_value 字段。" + NEWOP_NOTE),
    dict(id="N4", category="newop", rows=TAG_ROWS, checker=c_tags,
         prompt="tags 字段是字符串列表，把它用中文顿号“、”拼接成一个字符串写入 tags_str 字段（空列表得到空字符串）。" + NEWOP_NOTE),
]

# Human baseline: minutes for an engineer who already knows DataFlow, per category.
# See README for the step-by-step breakdown behind these numbers.
BASELINE_MIN = {"rule": 30, "llm": 45, "combo": 75, "newop": 120}
