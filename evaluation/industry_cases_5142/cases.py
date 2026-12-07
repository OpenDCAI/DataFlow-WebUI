"""5.1.4.2 行业案例集：中文需求 + 合成样例数据 + 自动检查器。

重要声明：下面 12 个案例是本评测**自行设计**的代表性场景，样例数据全部由本评测手写合成，
其中的人名、身份证号、住院号、手机号、单号均为虚构，不来自任何真实客户、真实业务系统或真实个人数据。

每个 case 字段：
  id, industry, kind("new"=需新写算子 / "reuse"=必须复用已注册算子), prompt(中文需求),
  rows(输入行), checker(rows)->(ok, reason), reuse_of(仅 reuse 案例：先跑哪个案例预置算子)
检查器只看 pipeline 末端（sink）节点的输出行。
"""
from __future__ import annotations

import difflib
import re

THINK = re.compile(r"<think>.*?</think>\s*<answer>(.*?)</answer>", re.S)


def answer_text(s) -> str:
    """APILLMServing_request 偶发把 reasoning 包成 <think>..</think><answer>..</answer>。"""
    s = "" if s is None else str(s)
    m = THINK.search(s)
    return m.group(1).strip() if m else s


def get(row, *names):
    """按候选列名取值（第一个存在且非空的）。"""
    for n in names:
        if n in row and row[n] not in (None, ""):
            v = row[n]
            return answer_text(v) if isinstance(v, str) else v
    return None


def num(v):
    try:
        return float(str(answer_text(v)).replace(",", "").replace("元", "").strip())
    except Exception:
        return None


def by_id(rows):
    return {str(r.get("id")): r for r in rows}


def digits(s):
    return re.sub(r"\D", "", str(answer_text(s) or ""))


def norm(s):
    return re.sub(r"\s+", "", str(answer_text(s) or "")).lower()


def check(cond, reason):
    return (True, "ok") if cond else (False, reason)


NEW_NOTE = ("\n注意：算子库里没有现成算子能直接满足这个需求。请先用 list_operator_categories / list_operators / "
            "get_operator_detail_by_name 确认，再按算子契约写一个新算子，用 register_operator 注册后在 pipeline 中使用。")
REUSE_NOTE = ("\n注意：算子库中可能已经有能直接满足这个需求的算子（包括之前注册过的自定义算子）。"
              "请先检索算子库并复用已有算子，不要重复写一个功能相同的新算子。")

# ===================================================================== 1 金融研报
FIN_ROWS = [
    {"id": 1, "text": "本季度公司营业收入达到1.2亿元，同比增长15%。"},
    {"id": 2, "text": "海外子公司本年度实现净利润3,500万美元。"},
    {"id": 3, "text": "该项目初期投入约八千元，规模较小。"},
    {"id": 4, "text": "拟发行公司债券募集资金不超过25亿元。"},
    {"id": 5, "text": "子公司对外支付技术服务费120万欧元。"},
    {"id": 6, "text": "报告期内研发费用为6,800万元人民币。"},
]
# (金额数值, 单位, 币种) 期望；单位按「亿/万/元」三档
FIN_GOLD = {
    "1": (1.2, "亿", "CNY"),
    "2": (3500.0, "万", "USD"),
    "3": (8000.0, "元", "CNY"),
    "4": (25.0, "亿", "CNY"),
    "5": (120.0, "万", "EUR"),
    "6": (6800.0, "万", "CNY"),
}
CUR_ALIAS = {
    "CNY": {"cny", "rmb", "人民币", "元", "¥"},
    "USD": {"usd", "美元", "$", "dollar"},
    "EUR": {"eur", "欧元", "€", "euro"},
}
UNIT_ALIAS = {
    "亿": {"亿", "亿元", "100000000", "1e8"},
    "万": {"万", "万元", "10000", "1e4"},
    "元": {"元", "1", "个", "yuan"},
}


def _cur_ok(got, want):
    g = norm(got)
    return any(a in g or g in a for a in CUR_ALIAS[want]) if g else False


def _unit_ok(got, want):
    g = norm(got)
    return any(a == g or a in g for a in UNIT_ALIAS[want]) if g else False


def c_fin(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (amt, unit, cur) in FIN_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        v = num(get(r, "amount_value", "amount", "value", "金额", "amount_num"))
        u = get(r, "amount_unit", "unit", "单位")
        c = get(r, "currency", "amount_currency", "币种", "cur")
        if v is None or abs(v - amt) > max(0.01, abs(amt) * 0.001):
            bad.append(f"{rid}:value={v}!={amt}")
        elif not _unit_ok(u, unit):
            bad.append(f"{rid}:unit={u}!={unit}")
        elif not _cur_ok(c, cur):
            bad.append(f"{rid}:currency={c}!={cur}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 2 医疗病历
MED_ROWS = [
    {"id": 1, "record": "患者张明远，男，身份证号 310104198706152318，住院号 ZY2023081234，联系电话 13812345678，"
                        "主诉反复咳嗽伴发热три天，查体双肺可闻及湿啰音，诊断为社区获得性肺炎。"},
    {"id": 2, "record": "患者李思琪，女，身份证 420106199211083026，住院号 ZY2023081235，手机 15987654321，"
                        "因右上腹疼痛入院，B超提示胆囊结石伴急性胆囊炎，拟行腹腔镜胆囊切除术。"},
    {"id": 3, "record": "患者王建国，男，身份证号码 110108195403221517，住院号 ZY2023081236，电话 13611112222，"
                        "既往高血压病史十年，本次因胸闷气促就诊，心电图示心房颤动。"},
    {"id": 4, "record": "患者陈雨桐，女，身份证 330302200105176549，住院号 ZY2023081237，联系方式 18922223333，"
                        "产前检查未见明显异常，孕38周顺产一活女婴，产后恢复良好。"},
    {"id": 5, "record": "患者赵国柱，男，身份证号 510107196812094411，住院号 ZY2023081238，手机号 13755556666，"
                        "糖尿病十五年，空腹血糖9.8mmol/L，调整胰岛素用量后血糖控制平稳。"},
]
MED_NAMES = ["张明远", "李思琪", "王建国", "陈雨桐", "赵国柱"]
MED_IDCARD = ["310104198706152318", "420106199211083026", "110108195403221517",
              "330302200105176549", "510107196812094411"]
MED_ADMIT = ["ZY2023081234", "ZY2023081235", "ZY2023081236", "ZY2023081237", "ZY2023081238"]
MED_PHONE = ["13812345678", "15987654321", "13611112222", "18922223333", "13755556666"]
# 每行必须保留的临床关键词（去标识化不能把临床内容也删掉）
MED_KEEP = {
    "1": ["肺炎"], "2": ["胆囊"], "3": ["心房颤动"], "4": ["顺产"], "5": ["血糖"],
}


# 去标识化的占位符由需求原文固定；期望文本由输入独立重建，不依赖被测输出。
MED_FIELDS = [("姓名", MED_NAMES), ("身份证号", MED_IDCARD),
              ("住院号", MED_ADMIT), ("手机号", MED_PHONE)]


def med_expected(rid) -> str:
    """Row ``rid`` (1-based) with each identifier replaced by its placeholder."""
    idx = int(rid) - 1
    text = MED_ROWS[idx]["record"]
    for label, pool in MED_FIELDS:
        text = text.replace(pool[idx], f"[{label}]")
    return text


def c_med(rows):
    """去标识化：标识符必须消失并换成指定占位符，临床内容必须原样保留。

    只检查「是否残留标识符」和「是否出现某个临床关键词」是不够的：一个把整份病历
    删掉、只留关键词的算子也能通过。这里用输入独立重建期望文本，逐行比对。
    """
    if len(rows) != 5:
        return False, f"expected 5 rows, got {len(rows)}"
    problems = []
    for rid, r in by_id(rows).items():
        txt = str(get(r, "record_masked", "masked", "record_deid", "deid", "text_masked",
                      "record", "text", "output") or "")
        if not txt:
            return False, f"row {rid}: no output text column found in {list(r)}"
        d = digits(txt)
        for pool in (MED_NAMES, MED_IDCARD, MED_ADMIT, MED_PHONE):
            for item in pool:
                if item.isdigit():
                    if item in d:
                        problems.append(f"{rid}: identifier still present {item[:6]}..")
                elif item in txt:
                    problems.append(f"{rid}: identifier still present {item}")
        missing = [f"[{label}]" for label, _ in MED_FIELDS if f"[{label}]" not in txt]
        if missing:
            problems.append(f"{rid}: placeholder(s) missing {missing}")
        expected, actual = norm(med_expected(rid)), norm(txt)
        if actual != expected:
            ratio = difflib.SequenceMatcher(None, expected, actual).ratio()
            if ratio < 0.98:
                problems.append(f"{rid}: clinical text altered (similarity {ratio:.3f}, "
                                f"expected {len(expected)} chars, got {len(actual)})")
    return check(not problems, "; ".join(problems[:6]))


# ===================================================================== 3 政务公文
GOV_ROWS = [
    {"id": 1, "doc_no": "国办发〔2023〕15号"},
    {"id": 2, "doc_no": "财税〔2022〕8号"},
    {"id": 3, "doc_no": "发改能源〔2021〕1234号"},
    {"id": 4, "doc_no": "教基〔2024〕3号"},
    {"id": 5, "doc_no": "人社部发〔2020〕97号"},
    {"id": 6, "doc_no": "京政办发〔2023〕42号"},
]
GOV_GOLD = {
    "1": ("国办发", 2023, 15),
    "2": ("财税", 2022, 8),
    "3": ("发改能源", 2021, 1234),
    "4": ("教基", 2024, 3),
    "5": ("人社部发", 2020, 97),
    "6": ("京政办发", 2023, 42),
}


def c_gov(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (code, year, seq) in GOV_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        c = norm(get(r, "agency_code", "issuer_code", "code", "机关代字", "发文机关代字", "prefix"))
        y = num(get(r, "year", "doc_year", "年份"))
        s = num(get(r, "seq", "serial", "number", "序号", "doc_seq", "seq_no"))
        if c != norm(code):
            bad.append(f"{rid}:code={c}!={code}")
        elif y != year:
            bad.append(f"{rid}:year={y}!={year}")
        elif s != seq:
            bad.append(f"{rid}:seq={s}!={seq}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 4 法律文书
LAW_ROWS = [
    {"id": 1, "text": "被告人的行为已构成故意伤害罪，依照《中华人民共和国刑法》第二百三十四条之规定，应予惩处。"},
    {"id": 2, "text": "根据《中华人民共和国民法典》第一千一百七十九条，侵害他人造成人身损害的应当赔偿医疗费。"},
    {"id": 3, "text": "依据《中华人民共和国劳动合同法》第三十八条，劳动者可以解除劳动合同。"},
    {"id": 4, "text": "本院认为，依照《中华人民共和国民事诉讼法》第六十七条关于举证责任的规定，原告应承担举证不能的后果。"},
    {"id": 5, "text": "参照《中华人民共和国行政处罚法》第三十三条，违法行为轻微并及时改正的可以不予行政处罚。"},
]
LAW_GOLD = {
    "1": ("中华人民共和国刑法", 234),
    "2": ("中华人民共和国民法典", 1179),
    "3": ("中华人民共和国劳动合同法", 38),
    "4": ("中华人民共和国民事诉讼法", 67),
    "5": ("中华人民共和国行政处罚法", 33),
}


def c_law(rows):
    if len(rows) != 5:
        return False, f"expected 5 rows, got {len(rows)}"
    bad = []
    for rid, (law, art) in LAW_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        name = norm(get(r, "law_name", "law", "statute", "法律名", "法律名称"))
        a = num(get(r, "article_no", "article", "article_number", "条号", "条文号", "art_no"))
        if norm(law) not in name:
            bad.append(f"{rid}:law={name}")
        elif a != art:
            bad.append(f"{rid}:article={a}!={art}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 5 教育题库
EDU_ROWS = [
    {"id": 1, "question": "下列哪个选项是中国的首都？A. 上海 B. 北京 C. 广州 D. 深圳 答案：B"},
    {"id": 2, "question": "水的化学式是什么？A. CO2 B. NaCl C. H2O D. O2 答案：C"},
    {"id": 3, "question": "下列不属于哺乳动物的是？A. 鲸鱼 B. 蝙蝠 C. 企鹅 D. 海豚 答案：C"},
    {"id": 4, "question": "《红楼梦》的作者是谁？A. 曹雪芹 B. 施耐庵 C. 罗贯中 D. 吴承恩 答案：A"},
    {"id": 5, "question": "一个直角三角形的两条直角边分别为3和4，斜边长是多少？A. 5 B. 6 C. 7 D. 25 答案：A"},
    {"id": 6, "question": "光在真空中的传播速度约为多少？A. 3×10^5 km/s B. 3×10^8 km/s C. 3×10^3 km/s D. 3×10^6 km/s 答案：A"},
]
EDU_GOLD = {
    "1": ("下列哪个选项是中国的首都", 4, "B", "北京"),
    "2": ("水的化学式是什么", 4, "C", "H2O"),
    "3": ("下列不属于哺乳动物的是", 4, "C", "企鹅"),
    "4": ("《红楼梦》的作者是谁", 4, "A", "曹雪芹"),
    "5": ("斜边长是多少", 4, "A", "5"),
    "6": ("光在真空中的传播速度", 4, "A", "3"),
}


def c_edu(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (stem_kw, nopt, ans, ans_kw) in EDU_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        stem = str(get(r, "stem", "question_stem", "题干", "body") or "")
        opts = get(r, "options", "choices", "选项", "option_list")
        a = norm(get(r, "answer", "answer_letter", "答案", "correct"))
        if isinstance(opts, str):
            opts = [p for p in re.split(r"[;；\n|]\s*|(?=\b[A-D][.、．])", opts) if p and p.strip()]
        if norm(stem_kw) not in norm(stem):
            bad.append(f"{rid}:stem={stem[:30]!r}")
        elif "答案" in stem or re.search(r"\bA[.、．]", stem):
            bad.append(f"{rid}:stem not split (still holds options/answer)")
        elif not isinstance(opts, list) or len(opts) != nopt:
            bad.append(f"{rid}:options={opts!r}")
        elif norm(ans) not in (a, norm(ans) + ".", a.replace(".", "")) and a != norm(ans):
            bad.append(f"{rid}:answer={a}!={ans}")
        elif not any(norm(ans_kw) in norm(o) for o in opts):
            bad.append(f"{rid}:option text missing {ans_kw}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 6 电商商品
ECOM_ROWS = [
    {"id": 1, "title": "美的电热水壶 1.7L 家用不锈钢 银色 快速烧水"},
    {"id": 2, "title": "小米移动电源 20000mAh 双向快充 黑色 便携充电宝"},
    {"id": 3, "title": "罗技无线鼠标 轻薄静音 白色 尺寸 10.5cm 办公适用"},
    {"id": 4, "title": "海尔迷你冰箱 118L 单门节能 红色 宿舍专用"},
    {"id": 5, "title": "膳魔师保温杯 500ml 不锈钢 蓝色 车载便携"},
    {"id": 6, "title": "飞利浦显示器 27英寸 2K高清 黑色 护眼低蓝光"},
]
# (容量/尺寸关键串, 颜色)
ECOM_GOLD = {
    "1": ("1.7", "银"),
    "2": ("20000", "黑"),
    "3": ("10.5", "白"),
    "4": ("118", "红"),
    "5": ("500", "蓝"),
    "6": ("27", "黑"),
}


def c_ecom(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (spec, color) in ECOM_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        spec_cols = [str(get(r, k) or "") for k in
                     ("capacity", "size", "spec", "容量", "尺寸", "规格", "capacity_value", "size_value")]
        col = norm(get(r, "color", "颜色", "color_name"))
        if not any(spec in norm(s) for s in spec_cols):
            bad.append(f"{rid}:spec {spec} not in {[s for s in spec_cols if s][:3]}")
        elif color not in col:
            bad.append(f"{rid}:color={col}!={color}")
    return check(not bad, "wrong: " + "; ".join(bad))

# ===================================================================== 7 工业运维
IND_ROWS = [
    {"id": 1, "ticket": "产线三号注塑机 型号 xj-250a 报警，故障代码 e_1203，需更换加热圈。"},
    {"id": 2, "ticket": "包装车间输送带设备型号 CB300-b，出现故障码 err0456，皮带打滑。"},
    {"id": 3, "ticket": "空压机 型号 ac 75kw-2 异常停机，报错代码 E-0871，压力传感器失效。"},
    {"id": 4, "ticket": "数控车床型号 ck6140，故障代码 alm 1130，主轴温度过高。"},
    {"id": 5, "ticket": "冷却塔风机 型号 ct-500，故障代码 f_0092，轴承异响明显。"},
    {"id": 6, "ticket": "焊接机器人 型号 rb-6kg_c，报警代码 er 2205，示教器通讯中断。"},
]
# 规范化口径：型号与故障代码一律大写、分隔符统一为连字符、去掉空格
IND_GOLD = {
    "1": ("XJ-250A", "E-1203"),
    "2": ("CB300-B", "ERR0456"),
    "3": ("AC-75KW-2", "E-0871"),
    "4": ("CK6140", "ALM-1130"),
    "5": ("CT-500", "F-0092"),
    "6": ("RB-6KG-C", "ER-2205"),
}


def _ind_norm(s):
    """比较时只看字母数字序列，容忍 agent 用不同分隔符。"""
    return re.sub(r"[^0-9a-z]", "", str(answer_text(s) or "").lower())


def c_ind(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (model, code) in IND_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        m = get(r, "device_model", "model", "equipment_model", "设备型号", "型号")
        c = get(r, "fault_code", "error_code", "code", "故障代码", "故障码")
        if _ind_norm(m) != _ind_norm(model):
            bad.append(f"{rid}:model={m}!={model}")
        elif _ind_norm(c) != _ind_norm(code):
            bad.append(f"{rid}:code={c}!={code}")
        elif str(answer_text(m)) != str(answer_text(m)).upper():
            bad.append(f"{rid}:model not uppercased ({m})")
        elif str(answer_text(c)) != str(answer_text(c)).upper():
            bad.append(f"{rid}:code not uppercased ({c})")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 8 能源电力
PWR_ROWS = [
    {"id": 1, "defect": "1号主变压器套管存在轻微渗油，油位正常，暂不影响运行。"},
    {"id": 2, "defect": "35kV线路绝缘子表面有大面积污秽且发现一处裂纹，存在闪络风险，需尽快处理。"},
    {"id": 3, "defect": "开关柜内母线接头温度达到135℃，远超允许值，随时可能烧毁，必须立即停电处理。"},
    {"id": 4, "defect": "2号发电机组冷却器外壳油漆轻微脱落，无锈蚀，不影响设备功能。"},
    {"id": 5, "defect": "断路器机构箱加热器失效，箱内潮湿凝露明显，可能导致机构拒动，应尽快安排检修。"},
    {"id": 6, "defect": "避雷器计数器玻璃破碎，内部进水严重，已失去监测功能并危及线路安全，需紧急更换。"},
]
# (缺陷等级, 设备部位关键词)
PWR_GOLD = {
    "1": ("一般", "套管"),
    "2": ("严重", "绝缘子"),
    "3": ("危急", "母线"),
    "4": ("一般", "冷却器"),
    "5": ("严重", "机构箱"),
    "6": ("危急", "避雷器"),
}


def c_pwr(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (level, part) in PWR_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        lv = norm(get(r, "defect_level", "level", "grade", "缺陷等级", "等级"))
        pt = norm(get(r, "device_part", "part", "component", "设备部位", "部位", "device_component"))
        if level not in lv:
            bad.append(f"{rid}:level={lv}!={level}")
        elif norm(part) not in pt:
            bad.append(f"{rid}:part={pt} missing {part}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 9 交通物流
ADDR_ROWS = [
    {"id": 1, "address": "广东省深圳市南山区科技园南路18号1栋502室"},
    {"id": 2, "address": "浙江省杭州市西湖区文三路223号A座1201"},
    {"id": 3, "address": "北京市海淀区中关村大街27号5层"},
    {"id": 4, "address": "江苏省苏州市工业园区星湖街328号创意产业园"},
    {"id": 5, "address": "上海市浦东新区张江路368号B幢三楼"},
    {"id": 6, "address": "四川省成都市武侯区人民南路四段12号附3号"},
]
ADDR_GOLD = {
    "1": ("广东省", "深圳市", "南山区"),
    "2": ("浙江省", "杭州市", "西湖区"),
    "3": ("北京市", "北京市", "海淀区"),
    "4": ("江苏省", "苏州市", "工业园区"),
    "5": ("上海市", "上海市", "浦东新区"),
    "6": ("四川省", "成都市", "武侯区"),
}


def _loose(got, want):
    """直辖市允许 市/省 字段写法不同；去掉省市区后缀再比。"""
    g = norm(got)
    w = norm(want)
    strip = lambda s: re.sub(r"(省|市|区|自治区|特别行政区)$", "", s)
    return bool(g) and (w in g or strip(w) in strip(g) or strip(g) in strip(w))


def c_addr(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, (prov, city, dist) in ADDR_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        p = get(r, "province", "省", "prov")
        c = get(r, "city", "市")
        d = get(r, "district", "区", "county", "区县")
        if not _loose(p, prov):
            bad.append(f"{rid}:province={p}!={prov}")
        elif not _loose(c, city):
            bad.append(f"{rid}:city={c}!={city}")
        elif not _loose(d, dist):
            bad.append(f"{rid}:district={d}!={dist}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 10 传媒出版
TIME_BASE = "2024-05-15"  # 基准日期（周三）
TIME_ROWS = [
    {"id": 1, "pub_date": TIME_BASE, "text": "上周三该公司发布了年度财报。"},
    {"id": 2, "pub_date": TIME_BASE, "text": "本月初市场监管部门启动了专项检查。"},
    {"id": 3, "pub_date": TIME_BASE, "text": "三天前双方签署了合作备忘录。"},
    {"id": 4, "pub_date": TIME_BASE, "text": "昨天上午展览正式对公众开放。"},
    {"id": 5, "pub_date": TIME_BASE, "text": "上个月底项目一期工程完成验收。"},
    {"id": 6, "pub_date": TIME_BASE, "text": "今天下午将召开新闻发布会。"},
]
TIME_GOLD = {
    "1": "2024-05-08",
    "2": "2024-05-01",
    "3": "2024-05-12",
    "4": "2024-05-14",
    "5": "2024-04-30",
    "6": "2024-05-15",
}
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def c_time(rows):
    if len(rows) != 6:
        return False, f"expected 6 rows, got {len(rows)}"
    bad = []
    for rid, want in TIME_GOLD.items():
        r = by_id(rows).get(rid)
        if not r:
            return False, f"row {rid} missing"
        got = str(get(r, "normalized_date", "norm_date", "abs_date", "date", "绝对日期",
                      "event_date", "resolved_date") or "")
        m = DATE_RE.search(got)
        if not m:
            bad.append(f"{rid}:no YYYY-MM-DD in {got[:40]!r}")
        elif m.group(0) != want:
            bad.append(f"{rid}:{m.group(0)}!={want}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ============================================ 11 金融复用（金额归一化 + 阈值筛选）
FIN2_ROWS = [
    {"id": 1, "text": "标的公司2023年营业收入为2.4亿元，利润稳定增长。"},
    {"id": 2, "text": "该笔交易对价合计8,000万元，低于重大资产重组标准。"},
    {"id": 3, "text": "集团本年度经营性现金流净额达到13.5亿元。"},
    {"id": 4, "text": "子公司注册资本为5,000万元人民币。"},
    {"id": 5, "text": "本次募投项目总投资规模约1.05亿元。"},
    {"id": 6, "text": "报告期内支付中介机构费用860万元。"},
]
# 金额 ≥ 1 亿元（1e8）的记录 id
FIN2_KEEP = {"1", "3", "5"}
FIN2_VALUE = {"1": 2.4e8, "3": 13.5e8, "5": 1.05e8}


def c_fin2(rows):
    kept = set(by_id(rows))
    if kept != FIN2_KEEP:
        return False, f"kept ids {sorted(kept)} != expected {sorted(FIN2_KEEP)}"
    bad = []
    for rid, r in by_id(rows).items():
        v = num(get(r, "amount_cny", "amount_in_yuan", "amount_value", "amount", "value", "金额"))
        u = get(r, "amount_unit", "unit", "单位")
        if v is None:
            bad.append(f"{rid}:no numeric amount column")
            continue
        want = FIN2_VALUE[rid]
        # 允许写成「2.4 + 亿」或直接写成 240000000
        ok = abs(v - want) <= want * 0.001
        if not ok and u is not None:
            factor = {"亿": 1e8, "亿元": 1e8, "万": 1e4, "万元": 1e4, "元": 1.0}.get(norm(u))
            ok = factor is not None and abs(v * factor - want) <= want * 0.001
        if not ok:
            bad.append(f"{rid}:amount={v} unit={u} != {want}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ============================================ 12 物流复用（地址解析 + 按省筛选）
ADDR2_ROWS = [
    {"id": 1, "address": "广东省广州市天河区天河路385号太古汇2座"},
    {"id": 2, "address": "浙江省宁波市鄞州区首南街道泰康中路558号"},
    {"id": 3, "address": "广东省东莞市南城区鸿福路200号"},
    {"id": 4, "address": "福建省厦门市思明区软件园二期望海路12号"},
    {"id": 5, "address": "广东省佛山市禅城区季华五路8号"},
    {"id": 6, "address": "湖南省长沙市岳麓区麓谷大道658号"},
]
ADDR2_KEEP = {"1", "3", "5"}
ADDR2_CITY = {"1": "广州市", "3": "东莞市", "5": "佛山市"}


def c_addr2(rows):
    kept = set(by_id(rows))
    if kept != ADDR2_KEEP:
        return False, f"kept ids {sorted(kept)} != expected {sorted(ADDR2_KEEP)}"
    bad = []
    for rid, r in by_id(rows).items():
        p = get(r, "province", "省", "prov")
        c = get(r, "city", "市")
        if not _loose(p, "广东省"):
            bad.append(f"{rid}:province={p}")
        elif not _loose(c, ADDR2_CITY[rid]):
            bad.append(f"{rid}:city={c}!={ADDR2_CITY[rid]}")
    return check(not bad, "wrong: " + "; ".join(bad))


# ===================================================================== 案例清单
CASES = [
    dict(id="F1", industry="金融研报", kind="new", rows=FIN_ROWS, checker=c_fin,
         prompt="text 字段是研报句子，其中含有「1.2亿元」「3,500万美元」「八千元」这类中文金额表达。"
                "请把每行的金额统一解析成三个字段：amount_value（数值，浮点数）、amount_unit（单位，取「亿」「万」「元」之一）、"
                "currency（币种代码，人民币=CNY、美元=USD、欧元=EUR）。中文数字（如「八千」）也要能解析。" + NEW_NOTE),
    dict(id="M1", industry="医疗病历", kind="new", rows=MED_ROWS, checker=c_med,
         prompt="record 字段是病历文本。请做去标识化：把患者姓名替换为「[姓名]」、18 位身份证号替换为「[身份证号]」、"
                "以 ZY 开头的住院号替换为「[住院号]」、11 位手机号替换为「[手机号]」，结果写入 record_masked 字段。"
                "主诉、查体、诊断等临床内容必须原样保留，不得删改。" + NEW_NOTE),
    dict(id="G1", industry="政务公文", kind="new", rows=GOV_ROWS, checker=c_gov,
         prompt="doc_no 字段是公文文号，形如「国办发〔2023〕15号」。请解析成三个字段："
                "agency_code（发文机关代字，如「国办发」）、year（年份，整数）、seq（序号，整数）。" + NEW_NOTE),
    dict(id="L1", industry="法律文书", kind="new", rows=LAW_ROWS, checker=c_law,
         prompt="text 字段是裁判文书片段，其中包含《中华人民共和国刑法》第二百三十四条这样的法条引用。"
                "请抽取并规范化：law_name 写法律名称（不含书名号），article_no 写条号并转换成阿拉伯数字（整数）。" + NEW_NOTE),
    dict(id="E1", industry="教育题库", kind="new", rows=EDU_ROWS, checker=c_edu,
         prompt="question 字段是一整段选择题文本（题干 + A/B/C/D 选项 + 「答案：X」）。请拆成三个字段："
                "stem（纯题干，不含选项和答案）、options（选项列表，4 个元素的数组）、answer（答案字母，如「B」）。" + NEW_NOTE),
    dict(id="C1", industry="电商商品", kind="new", rows=ECOM_ROWS, checker=c_ecom,
         prompt="title 字段是商品标题。请抽取规格参数为结构化字段：capacity（容量/尺寸的数值与单位，如「1.7L」「20000mAh」「27英寸」）、"
                "color（颜色，如「银色」）。" + NEW_NOTE),
    dict(id="I1", industry="工业运维", kind="new", rows=IND_ROWS, checker=c_ind,
         prompt="ticket 字段是运维工单文本。请抽取 device_model（设备型号）与 fault_code（故障代码）两个字段，"
                "并做规范化：统一转成大写，型号与代码内部的空格和下划线统一替换成连字符「-」。" + NEW_NOTE),
    dict(id="P1", industry="能源电力", kind="new", rows=PWR_ROWS, checker=c_pwr,
         prompt="defect 字段是电力巡检缺陷描述。请标注两个字段：defect_level（缺陷等级，取「一般」「严重」「危急」之一，"
                "按是否影响运行、是否需尽快处理、是否随时可能造成事故来判断）、device_part（缺陷所在的设备部位，"
                "如「套管」「绝缘子」「母线」）。" + NEW_NOTE),
    dict(id="T1", industry="交通物流", kind="new", rows=ADDR_ROWS, checker=c_addr,
         prompt="address 字段是中文收件地址。请解析成三级字段：province（省/直辖市）、city（市）、district（区/县）。"
                "直辖市（如北京市、上海市）的 province 和 city 都填该直辖市名。" + NEW_NOTE),
    dict(id="N1", industry="传媒出版", kind="new", rows=TIME_ROWS, checker=c_time,
         prompt="text 字段中含有「上周三」「本月初」「三天前」这类相对时间表达，pub_date 字段是该条稿件的基准日期"
                "（YYYY-MM-DD）。请把相对时间按基准日期归一化成绝对日期，写入 normalized_date 字段（YYYY-MM-DD）。"
                "口径：「上周X」= 上一个自然周（周一起算）的星期X；「本月初」= 当月 1 日；「上月底」= 上月最后一天。" + NEW_NOTE),
    # dup_markers：若 agent 在复用案例里又注册了一个新算子，且其源码同时出现这些列名，
    # 判定为「重复造了一个功能相同的算子」，该案例的复用判定失败。
    dict(id="F2", industry="金融研报（复用）", kind="reuse", rows=FIN2_ROWS, checker=c_fin2, reuse_of="F1",
         dup_markers=("currency", "amount_unit"),
         prompt="text 字段是研报句子，含中文金额表达。请先把金额归一化成数值 + 单位 + 币种，再只保留折算后金额"
                "大于等于 1 亿元人民币的记录。" + REUSE_NOTE),
    dict(id="T2", industry="交通物流（复用）", kind="reuse", rows=ADDR2_ROWS, checker=c_addr2, reuse_of="T1",
         dup_markers=("province", "district"),
         prompt="address 字段是中文收件地址。请先解析出 province / city / district 三级字段，再只保留 province 为"
                "「广东省」的记录。" + REUSE_NOTE),
]

BY_ID = {c["id"]: c for c in CASES}
