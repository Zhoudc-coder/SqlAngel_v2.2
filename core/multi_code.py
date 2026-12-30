# -*- coding: utf-8 -*-
"""多码转换：在多类码之间互相转换。

下面的常量是项目一内置模板。运行时由项目注册表提供实际码型、表及字段。通过 Bracket_SN / CS_SN 两个“锚”把分散在各表中的码关联起来：
  - Table_Bracket绑码：SN=Bracket_SN(D结尾)，CS中支撑_Sn=CS_SN(7结尾)，及各类 Bracket_* 业务码；
  - Table_CA_CS绑码：SN=CS_SN(7结尾)，SNB/SNC=Slider_SN(M结尾)；
  - Table_CS模组绑码：SN=CS_SN(7结尾)，及 Swing_Arm / Arm_Base / Swing_Arm_Mirror 业务码；
  - Table_浮板绑码：SN=Bracket_SN(D结尾)，SN_Floor_L/R=Sink_Floor_SN(18位 A/B结尾)；
  - Table_搓动码绑码：SN=Bracket_SN(D结尾)，明码=48位SN。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .storage import RowStore
from db.connection import CODE_LOOKUP_SCAN_BATCH_SIZE, DbClient, read_latest_rows
from db.selection import Conflict, select_latest, timestamp

from .binding import Binding, check_unbind, key_of, read_for, recheck, resolve_master

ProgressFn = Callable[[int, int, str], None]

BRACKET_TABLE = "Table_Bracket绑码"
CUODONG_TABLE = "Table_搓动码绑码"
CA_CS_TABLE = "Table_CA_CS绑码"
CS_MODULE_TABLE = "Table_CS模组绑码"
FUBAN_TABLE = "Table_浮板绑码"

# 表 → 主键锚类型（"bracket"=Bracket_SN，"cs"=CS_SN）
TABLE_ANCHOR = {
    BRACKET_TABLE: "bracket",
    CUODONG_TABLE: "bracket",
    CA_CS_TABLE: "cs",
    CS_MODULE_TABLE: "cs",
    FUBAN_TABLE: "bracket",
}

# 输出列顺序（固定；48位SN 勾选时排最前）
# 每项 (表头, 类别key, 表, 字段)；表为 None 表示直接用锚值("bracket"/"cs")
OUTPUT_COLUMNS = [
    ("Bracket_SN", "Bracket_SN", None, "bracket"),
    ("CS_SN", "CS_SN", None, "cs"),
    ("SNB", "Slider_SN", CA_CS_TABLE, "SNB"),
    ("SNC", "Slider_SN", CA_CS_TABLE, "SNC"),
    (
        "Bracket_MD_S_C2177P602__Sn",
        "Bracket_MD_S_C2177P602__Sn",
        BRACKET_TABLE,
        "Bracket_MD_S_C2177P602__Sn",
    ),
    (
        "Bracket_TB_S_C2177P603__Sn",
        "Bracket_TB_S_C2177P603__Sn",
        BRACKET_TABLE,
        "Bracket_TB_S_C2177P603__Sn",
    ),
    (
        "Bracket_TB_N_C2177P605__Sn",
        "Bracket_TB_N_C2177P605__Sn",
        BRACKET_TABLE,
        "Bracket_TB_N_C2177P605__Sn",
    ),
    ("Swing_Arm_C2177P614-2__Sn", "Swing_Arm_C2177P614", CS_MODULE_TABLE, "Swing_Arm_C2177P614-2__Sn"),
    ("Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606", CS_MODULE_TABLE, "Arm_Base_C2177P606-2__Sn"),
    (
        "Swing_Arm_Mirror_C2177P615-2__Sn",
        "Swing_Arm_Mirror_C2177P615",
        CS_MODULE_TABLE,
        "Swing_Arm_Mirror_C2177P615-2__Sn",
    ),
    (
        "Swing_Arm_Mirror_C2177P615-1__Sn",
        "Swing_Arm_Mirror_C2177P615",
        CS_MODULE_TABLE,
        "Swing_Arm_Mirror_C2177P615-1__Sn",
    ),
    ("Arm_Base_C2177P606-1__Sn", "Arm_Base_C2177P606", CS_MODULE_TABLE, "Arm_Base_C2177P606-1__Sn"),
    ("Swing_Arm_C2177P614-1__Sn", "Swing_Arm_C2177P614", CS_MODULE_TABLE, "Swing_Arm_C2177P614-1__Sn"),
    ("SN_Floor_L", "Sink_Floor_SN", FUBAN_TABLE, "SN_Floor_L"),
    ("SN_Floor_R", "Sink_Floor_SN", FUBAN_TABLE, "SN_Floor_R"),
]

# 48位SN 列（勾选时排最前）
SN48_COLUMN = ("48位SN", "SN48", CUODONG_TABLE, "明码")

# 输入类别：类别key -> (表, 搜索字段列表)
INPUT_CATEGORIES = {
    "Bracket_SN": (BRACKET_TABLE, ["SN"]),
    "CS_SN": (BRACKET_TABLE, ["CS中支撑_Sn"]),
    "SN48": (CUODONG_TABLE, ["明码"]),
    "Slider_SN": (CA_CS_TABLE, ["SNB", "SNC"]),
    "Bracket_MD_S_C2177P602__Sn": (BRACKET_TABLE, ["Bracket_MD_S_C2177P602__Sn"]),
    "Bracket_TB_S_C2177P603__Sn": (BRACKET_TABLE, ["Bracket_TB_S_C2177P603__Sn"]),
    "Bracket_TB_N_C2177P605__Sn": (BRACKET_TABLE, ["Bracket_TB_N_C2177P605__Sn"]),
    "Swing_Arm_C2177P614": (CS_MODULE_TABLE, ["Swing_Arm_C2177P614-2__Sn", "Swing_Arm_C2177P614-1__Sn"]),
    "Arm_Base_C2177P606": (CS_MODULE_TABLE, ["Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606-1__Sn"]),
    "Swing_Arm_Mirror_C2177P615": (
        CS_MODULE_TABLE,
        ["Swing_Arm_Mirror_C2177P615-2__Sn", "Swing_Arm_Mirror_C2177P615-1__Sn"],
    ),
    "Sink_Floor_SN": (FUBAN_TABLE, ["SN_Floor_L", "SN_Floor_R"]),
}

# 类别显示名（勾选列表顺序）
CATEGORY_LABELS = [
    ("SN48", "48位SN"),
    ("Bracket_SN", "Bracket_SN"),
    ("CS_SN", "CS_SN"),
    ("Slider_SN", "Slider_SN"),
    ("Bracket_MD_S_C2177P602__Sn", "Bracket_MD_S_C2177P602__Sn"),
    ("Bracket_TB_S_C2177P603__Sn", "Bracket_TB_S_C2177P603__Sn"),
    ("Bracket_TB_N_C2177P605__Sn", "Bracket_TB_N_C2177P605__Sn"),
    ("Swing_Arm_C2177P614", "Swing_Arm_C2177P614"),
    ("Arm_Base_C2177P606", "Arm_Base_C2177P606"),
    ("Swing_Arm_Mirror_C2177P615", "Swing_Arm_Mirror_C2177P615"),
    ("Sink_Floor_SN", "Sink_Floor_SN"),
]

# 表头别名（导入时识别列）
CATEGORY_ALIASES = {
    "SN48": ["48位SN", "明码", "产品序列号", "Serial Number", "48位"],
    "Bracket_SN": [
        "Bracket_SN",
        "bracket sn",
        "Bracket SN",
        "Bracket",
        "bracket",
        "支架SN",
        "支架序列号",
    ],
    "CS_SN": ["CS_SN", "cs sn", "CS SN", "CS中支撑_Sn", "CS_Sn", "CS", "cs", "CS序列号"],
    "Slider_SN": ["Slider_SN", "SNB", "SNC"],
    "Bracket_MD_S_C2177P602__Sn": ["Bracket_MD_S_C2177P602__Sn"],
    "Bracket_TB_S_C2177P603__Sn": ["Bracket_TB_S_C2177P603__Sn"],
    "Bracket_TB_N_C2177P605__Sn": ["Bracket_TB_N_C2177P605__Sn"],
    "Swing_Arm_C2177P614": [
        "Swing_Arm_C2177P614-2__Sn",
        "Swing_Arm_C2177P614-1__Sn",
        "Swing_Arm_C2177P614",
    ],
    "Arm_Base_C2177P606": ["Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606-1__Sn", "Arm_Base_C2177P606"],
    "Swing_Arm_Mirror_C2177P615": [
        "Swing_Arm_Mirror_C2177P615-2__Sn",
        "Swing_Arm_Mirror_C2177P615-1__Sn",
        "Swing_Arm_Mirror_C2177P615",
    ],
    "Sink_Floor_SN": ["Sink_Floor_SN", "SN_Floor_L", "SN_Floor_R"],
}

# 识别顺序（表头识别优先级）
CODE_ORDER = [
    "SN48",
    "Bracket_SN",
    "CS_SN",
    "Slider_SN",
    "Bracket_MD_S_C2177P602__Sn",
    "Bracket_TB_S_C2177P603__Sn",
    "Bracket_TB_N_C2177P605__Sn",
    "Swing_Arm_C2177P614",
    "Arm_Base_C2177P606",
    "Swing_Arm_Mirror_C2177P615",
    "Sink_Floor_SN",
]

# 9 位码结尾字符 -> 类别
_SUFFIX_MAP = {
    "D": "Bracket_SN",
    "7": "CS_SN",
    "M": "Slider_SN",
    "E": "Bracket_MD_S_C2177P602__Sn",
    "C": "Bracket_TB_S_C2177P603__Sn",
    "B": "Bracket_TB_N_C2177P605__Sn",
    "H": "Swing_Arm_C2177P614",
    "9": "Arm_Base_C2177P606",
    "I": "Swing_Arm_Mirror_C2177P615",
}


def detect_code_type_by_value(code: str) -> str | None:
    """按码特征（长度/结尾字符）判断码类别。"""
    c = (code or "").strip()
    n = len(c)
    if n == 48:
        return "SN48"
    if n == 18 and c[-1].upper() in ("A", "B"):
        return "Sink_Floor_SN"
    if n == 9:
        return _SUFFIX_MAP.get(c[-1].upper())
    return None


def detect_code_type_by_header(headers, sn_aliases=None):
    """按列标题识别码类别，返回 (列索引, 类别key, 表头) 或 None。"""
    aliases = {k: list(v) for k, v in CATEGORY_ALIASES.items()}
    if sn_aliases:
        for kind in sn_aliases:
            extra = sn_aliases.get(kind) or []
            for a in extra:
                a = str(a).strip()
                if a and a.lower() not in {str(x).lower() for x in aliases.get(kind, [])}:
                    aliases.setdefault(kind, []).append(a)
    for kind in dict.fromkeys([*CODE_ORDER, *aliases]):
        alias_set = {str(a).strip().lower() for a in aliases.get(kind, []) if str(a).strip()}
        for i, h in enumerate(headers):
            if h is not None and str(h).strip().lower() in alias_set:
                return i, kind, str(h).strip()
    return None


@dataclass(slots=True)
class _Conversion(Binding):
    category: str = ""
    records: dict = field(default_factory=dict)


def locate(items, read, inputs, anchors):
    """各安装位置都查，时间优先。禁止把旧输入码填回到新行。"""
    groups = {}
    for x in items:
        if not x.error:
            groups.setdefault(x.category, []).append(x)
    for category, group in groups.items():
        if category == "Bracket_SN":
            for x in group:
                x.bracket = x.code
            continue
        if category == "CS_SN":
            for x in group:
                x.cs = x.code
            continue
        table, positions = inputs[category]
        candidates = {}
        for pos in positions:
            for x, row in read_for(group, read, table, pos, lambda x: x.code, ["SN", *positions]):
                if row:
                    candidates.setdefault(x.code, {})[pos] = row
        for x in group:
            if x.error:
                continue
            found = candidates.get(x.code, {})
            if not found:
                x.fail(f"{table} 未找到该码", "未命中")
                continue
            row, note = select_latest(list(found.values()), table)
            if isinstance(note, Conflict):
                x.fail(note)
                continue
            if len(found) > 1:
                x.notes.append(
                    "跨位置命中，按最新记录选择 "
                    + "、".join(
                        f"{pos}→{key_of(value, 'SN')} {timestamp(value)}" for pos, value in found.items()
                    )
                )
            x.note("输入定位", row)
            anchor = key_of(row, "SN")
            if not anchor:
                x.fail("定位记录缺少 SN", "关联冲突")
            else:
                setattr(x, anchors[table], anchor)


def run_multi_code(
    client: DbClient,
    codes: list[str],
    selected_categories: list[str],
    forced_type: str | None = None,
    include_input_code: bool = True,
    progress: ProgressFn | None = None,
    *,
    registry=None,
) -> dict:
    if registry is None:
        from .registry import get_registry

        registry = get_registry()
    inputs, anchors = registry.inputs, registry.anchors
    selected = set(selected_categories)
    if not registry.links or selected - dict(registry.labels).keys():
        raise ValueError("当前项目缺少主关联或目标码规则与字段映射")
    master = registry.links["master"]
    columns = [col for col in registry.columns if col[1] in selected]
    headers = (["输入码"] if include_input_code else []) + [col[0] for col in columns]
    rows, errors, trace = RowStore(len(headers)), [], RowStore(7)
    total = len(codes)

    def read(*args):
        return read_latest_rows(client, *args)

    for start in range(0, total, CODE_LOOKUP_SCAN_BATCH_SIZE):
        batch = codes[start : start + CODE_LOOKUP_SCAN_BATCH_SIZE]
        if getattr(client, "stream_queries", False) is True:
            client.input_span = (start + 1, start + len(batch))
        if progress:
            progress(start, total, f"匹配输入码（第 {start + 1}–{start + len(batch)} 条）")
        items = []
        needed = {}
        for _, _, table, col in columns:
            if table:
                needed.setdefault(table, set()).add(col)
        for raw in batch:
            code = (raw or "").strip()
            kind = registry.codes.detect(code)
            x = _Conversion(code, category=kind or "")
            if not kind:
                x.fail("无法识别编码长度或尾字符", "格式异常")
            elif kind not in inputs:
                x.fail(f"当前项目未配置 {kind} 对应的表和字段", "格式异常")
            else:
                if forced_type and kind != forced_type:
                    x.notes.append("表头与码型不同，按实际码型 " + registry.titles[kind] + " 查询")
                table, fields = inputs[kind]
                needed.setdefault(table, set()).update(fields)
            items.append(x)
        locate(items, read, inputs, anchors)
        if progress:
            progress(start, total, "核对最新 Bracket 和 CS 关联")
        resolve_master(
            items,
            read,
            sorted(needed.get(master, [])),
            required=False,
            links=registry.links,
            rules=registry.guard_codes,
        )
        for x in items:
            if x.master:
                x.records[master] = x.master
            elif not x.error and x.category in ("Bracket_SN", "CS_SN"):
                x.fail("未找到该码对应的 Bracket 绑码记录", "未命中")
        check_unbind(client, items, read, registry.links)
        for table, fields in needed.items():
            if table == master:
                continue
            if progress:
                progress(start, total, "读取最新记录 " + table)
            targets = [
                x
                for x in items
                if not x.error and (inputs[x.category][0] == table or any(c[2] == table for c in columns))
            ]
            for x, row in read_for(
                targets, read, table, "SN", lambda x: x.downstream(anchors[table]), sorted(fields)
            ):
                if row:
                    x.records[table] = row
                    x.note(table, row)
                else:
                    x.missing.append("缺少 " + table)
        recheck(client, items, read, registry.links)
        for x in items:
            values = [x.code] if include_input_code else []
            if x.error:
                errors.append({"code": x.code, "error": x.error})
                values.extend([""] * len(columns))
            else:
                source, fields = inputs[x.category]
                current = x.records.get(source, {})
                actual = [key_of(current, f) for f in fields]
                if x.code not in actual:
                    x.notes.append(
                        f"原码与最新记录不同，请复核重绑或大小写，当前值 {' / '.join(actual) or '空'}"
                    )
                for title, target_kind, table, col in columns:
                    value = getattr(x, col) if table is None else key_of(x.records.get(table, {}), col)
                    if not value:
                        x.missing.append("目标为空 " + title)
                    elif registry.codes.detect(value) != target_kind:
                        x.notes.append("目标码与项目规则不符，保留原值 " + title)
                    values.append(value)
            rows.append(values)
            trace.append(x.record(len(rows)))
        if progress:
            progress(start + len(batch), total, "已完成本批转换")
    return {"headers": headers, "rows": rows.finish(), "errors": errors, "trace": trace.finish()}
