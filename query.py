#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
世界观查询脚本 v1.0
====================
设定库与AI之间的唯一入口。

用法：
    python query.py --mode=write   --codes=01-01-01人,01-00-01人          # 写作模式：按编码组装精简信息包
    python query.py --mode=setting --layer=地区 --count=4                 # 设定模式：按层级随机抽取实体
    python query.py --mode=setting --codes=01-01-01人,01-01-04能          # 设定模式：指定编码加载全文
    python query.py --mode=lottery                                        # 设定模式：无指定，全库随机抽取
    python query.py --mode=index                                          # 纯索引模式：输出全量索引表
    python query.py --mode=conflict --codes=01-01-01人                    # 冲突查询：查某编码涉及的冲突
    python query.py --mode=conflict --all                                 # 冲突查询：输出全量冲突表
    python query.py --mode=syncweb                                        # 同步网站：扫描文件系统→更新 index.html 文件树
"""

import os
import re
import sys
import argparse
import random
from pathlib import Path
from typing import Optional

# Windows 终端编码修复
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    sys.stderr.reconfigure(encoding='utf-8')

# ============================================================
#  路径配置
# ============================================================
ROOT = Path(__file__).resolve().parent
WORLD_ROOT = ROOT / "World_Name"
LEXICON_FILE = WORLD_ROOT / "00设_World_Lexicon.md"
CONFLICT_FILE = WORLD_ROOT / "World_Conflict.md"
INDEX_FILE = WORLD_ROOT / "World_Index.md"
INSPIRATION_INDEX = ROOT / "灵感库" / "灵感库_Index.md"
LOG_FILE = ROOT / "日志" / "工作日志.md"

# ============================================================
#  编码解析与转换
# ============================================================
# 编码系统中有两种格式：
#   文档格式：01-01-01人 / 01-00-01人 / 01-01-01能 / 00世15 / 01地01
#   文件格式：01-01人01 / 01人01 / 01-01能01 / 00世15 / 01地01
#
# 转换规则：
#   RR-RA-XX人 → RR-RA人XX (文件中人号在后号在中)
#   RR-RA-XX能 → RR-RA能XX
#   RR-00-XX人 → RR人XX (省略种族段)
#   00世XX / 01地XX / 01-01种XX → 格式不变

def doc_to_file(encoding: str) -> str:
    """将编码文档格式转换为文件命名格式"""
    e = encoding.strip()
    # RR-RA-XX人 → RR-RA人XX
    m = re.match(r'^(\d{2})-(\d{2})-(\d{2})人$', e)
    if m:
        rr, ra, xx = m.groups()
        if ra == '00':
            return f'{rr}人{xx}'
        return f'{rr}-{ra}人{xx}'
    # RR-RA-XX能 → RR-RA能XX
    m = re.match(r'^(\d{2})-(\d{2})-(\d{2})能$', e)
    if m:
        rr, ra, xx = m.groups()
        return f'{rr}-{ra}能{xx}'
    return e

def file_to_doc(encoding: str) -> str:
    """将文件命名格式转换为编码文档格式"""
    e = encoding.strip()
    # RR-RA人XX → RR-RA-XX人
    m = re.match(r'^(\d{2})-(\d{2})人(\d{2})$', e)
    if m:
        rr, ra, xx = m.groups()
        return f'{rr}-{ra}-{xx}人'
    # RR人XX → RR-00-XX人
    m = re.match(r'^(\d{2})人(\d{2})$', e)
    if m:
        rr, xx = m.groups()
        return f'{rr}-00-{xx}人'
    # RR-RA能XX → RR-RA-XX能
    m = re.match(r'^(\d{2})-(\d{2})能(\d{2})$', e)
    if m:
        rr, ra, xx = m.groups()
        return f'{rr}-{ra}-{xx}能'
    return e

def normalize(encoding: str) -> str:
    """统一转为文件格式用于查找"""
    return doc_to_file(encoding)

def get_entity_type(encoding: str) -> str:
    """判断编码类型：world / region / race / setting / character / ability / culture / unknown"""
    e = normalize(encoding)
    if e.startswith('00') and '设' in e:
        return 'world_setting'
    if re.match(r'^\d{2}地\d{2}$', e):
        return 'region_setting'
    if re.match(r'^\d{2}-\d{2}种\d{2}$', e):
        return 'culture'
    if re.match(r'^\d{2}-\d{2}能\d{2}$', e):
        return 'ability'
    if re.match(r'^\d{2}-\d{2}人\d{2}$', e):
        return 'race_character'
    if re.match(r'^\d{2}人\d{2}$', e):
        return 'region_character'
    if re.match(r'^\d{2}-\d{2}$', e):
        return 'race'
    if re.match(r'^\d{2}$', e):
        return 'region'
    return 'unknown'

def get_region_code(encoding: str) -> str:
    """从编码中提取地区编号"""
    m = re.match(r'^(\d{2})', normalize(encoding))
    return m.group(1) if m else '00'

# ============================================================
#  文件查找（启动时构建映射）
# ============================================================

_file_map: Optional[dict] = None
_conflict_map: Optional[dict] = None

def _build_file_maps():
    """启动时扫描一次，构建编码→路径映射"""
    global _file_map, _conflict_map
    _file_map = {}
    _conflict_map = {}
    for md in WORLD_ROOT.rglob("*.md"):
        if '.Secret' in md.name:
            continue
        name = md.stem  # 去掉 .md
        # 提取文件名中的编码部分（下划线前的第一段）
        parts = name.split('_')
        if parts:
            code_part = parts[0]
            if re.match(r'^\d{2}', code_part):
                if '_Settings' in name or '_Settings' in md.name:
                    _file_map[code_part] = md
                elif '_Conflict' in name:
                    _conflict_map[code_part] = md

def find_file_by_encoding(encoding: str) -> Optional[Path]:
    """根据编码查找 Settings 文件"""
    if _file_map is None:
        _build_file_maps()
    file_code = normalize(encoding)
    # 精确匹配
    if file_code in _file_map:
        return _file_map[file_code]
    return None

def find_conflict_file(encoding: str) -> Optional[Path]:
    """根据编码查找 Conflict 文件"""
    if _conflict_map is None:
        _build_file_maps()
    file_code = normalize(encoding)
    if file_code in _conflict_map:
        return _conflict_map[file_code]
    return None

def get_parent_index_chain(encoding: str) -> list[Path]:
    """获取编码的父级索引链：从实体所在目录向上扫描，收集所有 Index.md

    返回从近到远的 Index 文件列表（最近的在前）。
    例如抽到铸灵族角色时，返回：
      Characters_Index.md → 铸灵族_Index.md → 云鼎洲_Index.md → Regions_Index.md → World_Index.md
    """
    file_path = find_file_by_encoding(encoding)
    if not file_path:
        return []
    indexes = []
    current = file_path.parent
    world_root = WORLD_ROOT.resolve()
    while current.resolve() >= world_root:
        for idx in sorted(current.glob("*Index*.md"), key=lambda p: p.name):
            if idx not in indexes:
                indexes.append(idx)
        current = current.parent
    # 反转，使最近的在前
    indexes.reverse()
    return indexes

def format_parent_indexes(encoding: str, all_entries: list[dict]) -> str:
    """格式化输出某编码的父级索引链摘要"""
    chain = get_parent_index_chain(encoding)
    if not chain:
        return ''

    lines = []
    for idx in chain:
        rel = idx.relative_to(ROOT)
        try:
            content = idx.read_text(encoding='utf-8')
            parsed = parse_markdown_table(content)
            if parsed:
                lines.append(f'### 📂 {rel}')
                lines.append(format_index_summary(parsed))
                lines.append('')
        except Exception:
            lines.append(f'### 📂 {rel}')
            lines.append('（无法读取）')
            lines.append('')
    return '\n'.join(lines)

# ============================================================
#  Markdown 表格解析
# ============================================================

def parse_markdown_table(content: str) -> list[dict]:
    """解析 Markdown 中的所有表格，返回统一格式的条目列表"""
    entries = []
    lines = content.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # 检测表格头行（含 | 的行，下一行是分隔符）
        if '|' in line and i + 1 < len(lines):
            separator = lines[i + 1].strip()
            if re.match(r'^\|[\s\-:|]+\|$', separator):
                headers = [h.strip() for h in line.split('|') if h.strip()]
                i += 2  # 跳过分隔行
                while i < len(lines) and '|' in lines[i] and lines[i].strip().startswith('|'):
                    cells = [c.strip() for c in lines[i].split('|') if c.strip()]
                    row = {}
                    for j, header in enumerate(headers):
                        row[header] = cells[j] if j < len(cells) else ''
                    # 标准化输出
                    entry = _normalize_row(row)
                    if entry:
                        entries.append(entry)
                    i += 1
                continue
        i += 1
    return entries

def _normalize_row(row: dict) -> Optional[dict]:
    """将不同表格格式统一为标准条目"""
    # 查找编码列
    code = ''
    for key in ('编码', '涉及编码', '涉及方A编码'):
        if key in row and row[key]:
            code = row[key].strip()
            break

    if not code or code in ('—', '？'):
        return None
    # 跳过多值编码（如 "01-01能01、01-01能02"）— 这些是引用，不是定义
    if '、' in code or ',' in code:
        return None
    # 清理编码后缀（如 "01-01-04能、01（地区级）" → "01-01-04能"）
    code = re.split(r'[、,]', code)[0].strip()
    # 去掉括号注释
    code = re.sub(r'（.*?）', '', code).strip()

    # 查找名称
    name = ''
    for key in ('名称', '关键词', '地区', '种族', '人物', '信仰', '家族', '设定名称', '涉及方A', '创新关键词', '词条', '能力'):
        if key in row and row[key]:
            name = row[key].strip()
            break

    # 查找一句话定义
    desc = ''
    for key in ('一句话定义', '核心矛盾', '灵感描述', '待解决问题', '判断依据'):
        if key in row and row[key]:
            desc = row[key].strip()
            break

    # 查找类型
    entity_type = ''
    for key in ('类型', '目标维度'):
        if key in row and row[key]:
            entity_type = row[key].strip()
            break

    # 查找优点
    pros = ''
    for key in ('优点', '优点A'):
        if key in row and row[key]:
            pros = row[key].strip()
            break

    # 查找缺点
    cons = ''
    for key in ('缺点', '缺点A'):
        if key in row and row[key]:
            cons = row[key].strip()
            break

    # 查找详细文件
    detail_file = ''
    for key in ('详细文件',):
        if key in row and row[key]:
            detail_file = row[key].strip()
            break

    # 查找优先级
    priority = ''
    for key in ('优先级',):
        if key in row and row[key]:
            priority = row[key].strip()
            break

    # 查找状态
    status = ''
    for key in ('状态',):
        if key in row and row[key]:
            status = row[key].strip()
            break

    # 判断行类型
    row_type = 'entity'
    if '涉及方A' in row:
        row_type = 'conflict'
    if '创新关键词' in row:
        row_type = 'demand'
    if '灵感描述' in row:
        row_type = 'inspiration'

    result = {
        'code': file_to_doc(code),  # 统一转为文档格式输出
        'raw_code': code,
        'name': name,
        'desc': desc,
        'type': entity_type,
        'pros': pros,
        'cons': cons,
        'file': detail_file,
        'priority': priority,
        'status': status,
        'row_type': row_type,
    }

    # 冲突表额外字段
    if row_type == 'conflict':
        result['conflict_b'] = ''
        for key in ('涉及方B编码',):
            if key in row and row[key]:
                result['conflict_b'] = row[key].strip()
                break
        for key in ('涉及方B',):
            if key in row and row[key]:
                result['name_b'] = row[key].strip()
                break

    return result

# ============================================================
#  索引表构建
# ============================================================

def _discover_index_files() -> list[Path]:
    """发现所有 Index 文件"""
    index_files = []
    # 世界索引
    if INDEX_FILE.exists():
        index_files.append(INDEX_FILE)
    # 扫描所有 *Index*.md
    for md in WORLD_ROOT.rglob("*Index*.md"):
        if md not in index_files and '.Secret' not in md.name:
            index_files.append(md)
    # 灵感库索引
    if INSPIRATION_INDEX.exists():
        index_files.append(INSPIRATION_INDEX)
    return index_files

def load_all_index_entries() -> list[dict]:
    """加载所有 Index 文件中的实体条目"""
    entries = []
    seen = {}  # key → index in entries
    for idx_file in _discover_index_files():
        try:
            content = idx_file.read_text(encoding='utf-8')
            parsed = parse_markdown_table(content)
            for e in parsed:
                raw = e.get('raw_code', '')
                key = normalize(raw)
                if not key:
                    continue
                name = e.get('name', '')
                if key in seen:
                    # 去重：有名字的条目优先于无名字的
                    existing = entries[seen[key]]
                    if name and not existing.get('name'):
                        entries[seen[key]] = e
                        e['_source_index'] = str(idx_file.relative_to(ROOT))
                else:
                    seen[key] = len(entries)
                    e['_source_index'] = str(idx_file.relative_to(ROOT))
                    entries.append(e)
        except Exception:
            continue
    return entries

def load_lexicon() -> list[dict]:
    """加载所有词条文件"""
    entries = []
    seen = set()
    # 扫描 00设_World_Lexicon.md + 所有词XX文件
    lexicon_files = [LEXICON_FILE] if LEXICON_FILE.exists() else []
    for md in sorted(WORLD_ROOT.rglob('*词*.md')):
        if '.Secret' in md.name or md == LEXICON_FILE:
            continue
        lexicon_files.append(md)
    for md in lexicon_files:
        try:
            content = md.read_text(encoding='utf-8')
            lines = content.split('\n')
            i = 0
            while i < len(lines):
                line = lines[i].strip()
                if '|' in line and i + 1 < len(lines):
                    separator = lines[i + 1].strip()
                    if re.match(r'^\|[\s\-:|]+\|$', separator):
                        i += 2
                        while i < len(lines) and '|' in lines[i] and lines[i].strip().startswith('|'):
                            cells = [c.strip() for c in lines[i].split('|') if c.strip()]
                            if len(cells) >= 3:
                                code = cells[0]
                                term = cells[1]
                                defn = cells[2]
                                file_ref = cells[3] if len(cells) >= 4 else ''
                                if term not in seen:
                                    seen.add(term)
                                    entries.append({'code': code, 'term': term, 'def': defn, 'file': file_ref})
                            i += 1
                        continue
                i += 1
        except Exception:
            continue
    return entries

def load_conflict_entries() -> list[dict]:
    """加载 World_Conflict.md 中的所有冲突和需求池"""
    if not CONFLICT_FILE.exists():
        return []
    content = CONFLICT_FILE.read_text(encoding='utf-8')
    entries = parse_markdown_table(content)
    return entries

def load_inspiration_entries() -> list[dict]:
    """加载灵感库索引"""
    if not INSPIRATION_INDEX.exists():
        return []
    content = INSPIRATION_INDEX.read_text(encoding='utf-8')
    return parse_markdown_table(content)

# ============================================================
#  格式化输出
# ============================================================

def format_index_summary(entries: list[dict], filter_codes: list[str] = None) -> str:
    """格式化索引摘要，可按编码过滤"""
    lines = []
    filtered = entries
    if filter_codes:
        code_set = {normalize(c) for c in filter_codes}
        # 同时匹配文档格式和文件格式
        code_set_doc = set(filter_codes)
        filtered = [
            e for e in entries
            if normalize(e['raw_code']) in code_set
            or e['raw_code'] in code_set
            or e['code'] in code_set_doc
        ]

    for e in filtered:
        if not e['code']:
            continue
        status_tag = ''
        if e['status']:
            status_tag = f" [{e['status']}]"
        line = f"- **[{e['code']}]** {e['name']}"
        if e['desc']:
            line += f"：{e['desc']}"
        if e['pros'] or e['cons']:
            line += f"\n  - 优点：{e['pros']} ｜ 缺点：{e['cons']}"
        lines.append(line + status_tag)

    return '\n'.join(lines) if lines else '（无匹配条目）'

def format_conflict_summary(conflicts: list[dict], filter_codes: list[str] = None, index_entries: list[dict] = None) -> str:
    """格式化冲突摘要，可按编码过滤"""
    lines = []
    filtered = conflicts
    if filter_codes:
        code_set = {normalize(c) for c in filter_codes}
        code_set_doc = set(filter_codes)
        # 构建编码→名称映射（从索引条目中获取）
        code_name_map = {}
        if index_entries:
            for e in index_entries:
                if e.get('code'):
                    code_name_map[normalize(e.get('raw_code', ''))] = e.get('name', '')
                    code_name_map[e.get('code', '')] = e.get('name', '')

        filtered = []
        for c in conflicts:
            raw = c.get('raw_code', '')
            conflict_b = c.get('conflict_b', '')
            # 1. 按编码直接匹配（灵感库数据有编码列）
            if (normalize(raw) in code_set or raw in code_set or c.get('code', '') in code_set_doc
                or normalize(conflict_b) in code_set or conflict_b in code_set):
                filtered.append(c)
            # 2. 按名称模糊匹配（World_Conflict.md 数据没有编码列）
            else:
                name_a = c.get('name', '')
                name_b = c.get('name_b', '')
                for fcode in filter_codes:
                    # 从编码中提取实体名称关键词
                    doc_code = file_to_doc(fcode)
                    if doc_code in code_name_map:
                        keyname = code_name_map[doc_code]
                        if keyname and (keyname in name_a or keyname in name_b):
                            filtered.append(c)
                            break

    for c in filtered:
        if not c.get('name'):
            continue
        line = f"- **{c['code']}** {c['name']}"
        if c.get('name_b'):
            line += f" vs {c['name_b']}"
        if c.get('desc'):
            line += f"\n  - {c['desc']}"
        lines.append(line)

    return '\n'.join(lines) if lines else '（无相关冲突）'

def format_lexicon(lexicon: list[dict], filter_terms: list[str] = None) -> str:
    """格式化词条表，可按术语过滤"""
    if not filter_terms:
        lines = []
        for e in lexicon:
            file_ref = e.get('file', '')
            file_tag = f' → `{file_ref}`' if file_ref and file_ref != '？' else ''
            lines.append(f"- **[{e.get('code', '')}]** {e['term']}：{e['def']}{file_tag}")
        return '\n'.join(lines)

    filtered = [e for e in lexicon if any(t in e['term'] for t in filter_terms)]
    lines = []
    for e in filtered:
        file_ref = e.get('file', '')
        file_tag = f' → `{file_ref}`' if file_ref and file_ref != '？' else ''
        lines.append(f"- **[{e.get('code', '')}]** {e['term']}：{e['def']}{file_tag}")
    return '\n'.join(lines) if lines else '（无匹配词条）'

def load_entity_detail(file_path: Path) -> str:
    """加载实体详细设定文件"""
    if not file_path.exists():
        return f'⚠️ 文件不存在: {file_path}'
    content = file_path.read_text(encoding='utf-8')
    return content

# ============================================================
#  核心功能：设定模式（抽奖）
# ============================================================

def mode_setting(args):
    """设定模式：按层级随机抽取或指定编码加载全文"""
    all_entries = load_all_index_entries()
    lexicon = load_lexicon()
    wf_conflicts = load_conflict_entries()
    sp_entries = load_inspiration_entries()
    sp_conflicts = [e for e in sp_entries if e.get('row_type') == 'conflict' and e.get('name')]
    # 合并冲突源
    seen_ids = set()
    conflicts = []
    for c in sp_conflicts + wf_conflicts:
        if c.get('row_type') != 'conflict':
            continue
        cid = c.get('code', '')
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            conflicts.append(c)
        elif not cid:
            conflicts.append(c)

    # 过滤出有文件的实体
    valid_entries = [e for e in all_entries if e.get('file') and e['file'] != '？' and '✅' in e.get('status', '✅')]

    selected = []
    if args.codes:
        # 指定编码模式
        codes = [c.strip() for c in args.codes.split(',')]
        for code in codes:
            norm = normalize(code)
            found = [e for e in all_entries if normalize(e.get('raw_code', '')) == norm or normalize(e.get('code', '')) == norm]
            if found:
                selected.append(found[0])
            else:
                selected.append({
                    'code': file_to_doc(code),
                    'raw_code': code,
                    'name': '⚠️ 未在索引中找到',
                    'desc': '',
                    'file': '',
                    'pros': '',
                    'cons': '',
                    'priority': '',
                    'status': '',
                    'type': '',
                    'row_type': 'entity'
                })
    else:
        # 随机抽取模式
        if args.layer:
            layer_filter = args.layer
            layer_map = {
                '世界观': lambda e: e.get('type', '') in ('世界规则',) or normalize(e.get('raw_code', '')).startswith('00世'),
                '地区': lambda e: normalize(e.get('raw_code', '')).startswith('01') and not '-' in normalize(e.get('raw_code', '')) and '人' not in e.get('raw_code', ''),
                '种族': lambda e: re.match(r'^01-\d{2}$', normalize(e.get('raw_code', ''))),
                '能力': lambda e: '能' in e.get('raw_code', ''),
                '人物': lambda e: '人' in e.get('raw_code', ''),
                '地区设定': lambda e: re.match(r'^\d{2}地\d{2}$', normalize(e.get('raw_code', ''))),
            }
            if layer_filter in layer_map:
                valid_entries = [e for e in valid_entries if layer_map[layer_filter](e)]

        count = min(args.count or 3, len(valid_entries))
        # 按优先级加权（数字越小优先级越高，权重越大）
        weights = []
        for e in valid_entries:
            try:
                p = int(e.get('priority', '3'))
                weights.append(max(1, 6 - p))  # priority 1 → weight 5
            except ValueError:
                weights.append(3)

        if sum(weights) > 0:
            selected = random.choices(valid_entries, weights=weights, k=count)
            # 去重
            seen = set()
            deduped = []
            for s in selected:
                key = normalize(s.get('raw_code', ''))
                if key not in seen:
                    seen.add(key)
                    deduped.append(s)
            selected = deduped
        else:
            selected = random.sample(valid_entries, count)

    # ===== 输出 =====
    print('# 设定信息包')
    print()
    print(f'> 模式：设定模式（{"指定编码" if args.codes else f"随机抽取 x{len(selected)}"}）')
    print(f'> 抽取编码：{", ".join(s["code"] for s in selected)}')
    print()

    # 1. 全量索引表（轻量参考）
    print('## 一、全量索引表（世界全貌参考）')
    print()
    print(format_index_summary(all_entries))
    print()

    # 2. 每个实体的详细信息
    print('## 二、实体详细信息')
    print()
    for s in selected:
        print(f'### [{s["code"]}] {s["name"]}')
        print()
        if s.get('desc'):
            print(f'> {s["desc"]}')
            print()
        if s.get('pros'):
            print(f'- 优点：{s["pros"]}')
        if s.get('cons'):
            print(f'- 缺点：{s["cons"]}')
        print()

        if s.get('file') and s['file'] != '？':
            file_path = find_file_by_encoding(s['raw_code'])
            if file_path:
                print(f'<details><summary>展开详细设定文件：{file_path.name}</summary>')
                print()
                print(load_entity_detail(file_path))
                print()
                print('</details>')
                print()
            else:
                print(f'⚠️ 编码 {s["code"]} 的详细文件未找到')
                print()
        else:
            print(f'⚠️ 编码 {s["code"]} 的详细文件未创建')
            print()

    # 2.5 父级上下文索引链（向上遍历）
    seen_indexes = set()
    for s in selected:
        chain = get_parent_index_chain(s['raw_code'])
        for idx in chain:
            if idx not in seen_indexes:
                seen_indexes.add(idx)
    if seen_indexes:
        print('## 三、上下文索引链（从世界→地区→种族→实体）')
        print()
        # 从远到近排序（World_Name 排最前）
        for idx in sorted(seen_indexes, key=lambda p: str(p)):
            rel = str(idx.relative_to(ROOT)).replace('\\', '/')
            try:
                content = idx.read_text(encoding='utf-8')
                parsed = parse_markdown_table(content)
                if parsed:
                    print(f'### 📂 {rel}')
                    print(format_index_summary(parsed))
                    print()
            except Exception:
                print(f'### 📂 {rel}')
                print('（无法读取）')
                print()
        print()

    # 4. 相关冲突
    print('## 四、相关冲突')
    print()
    codes_for_filter = [s['raw_code'] for s in selected]
    conflict_str = format_conflict_summary(conflicts, codes_for_filter, all_entries)
    print(conflict_str)
    print()

    # 5. 词条表全量
    print('## 五、词条表')
    print()
    print(format_lexicon(lexicon))
    print()

    # 6. 可进一步查询的编码
    print('## 六、可进一步查询的编码')
    print()
    related = []
    for s in selected:
        for c in conflicts:
            raw_a = c.get('raw_code', '')
            raw_b = c.get('conflict_b', '')
            if normalize(raw_a) == normalize(s['raw_code']) and raw_b:
                related.append(raw_b)
            elif normalize(raw_b) == normalize(s['raw_code']) and raw_a:
                related.append(raw_a)
    related = list(set(related))
    if related:
        for r in related:
            match = [e for e in all_entries if normalize(e.get('raw_code', '')) == normalize(r)]
            desc = match[0]['desc'] if match else ''
            print(f'- **{file_to_doc(r)}** {desc}')
    else:
        print('（无关联编码）')

# ============================================================
#  核心功能：写作模式
# ============================================================

def mode_write(args):
    """写作模式：按大纲编码组装精简信息包"""
    if not args.codes:
        print('❌ 写作模式需要指定编码 --codes=01-01-01人,01-00-01人')
        sys.exit(1)

    codes = [c.strip() for c in args.codes.split(',')]
    all_entries = load_all_index_entries()
    lexicon = load_lexicon()
    wf_conflicts = load_conflict_entries()
    sp_entries = load_inspiration_entries()
    sp_conflicts = [e for e in sp_entries if e.get('row_type') == 'conflict' and e.get('name')]
    sp_inspirations = [e for e in sp_entries if e.get('row_type') == 'inspiration']
    # 合并冲突源（优先灵感库有编码的）
    seen_ids = set()
    conflicts = []
    for c in sp_conflicts + wf_conflicts:
        if c.get('row_type') != 'conflict':
            continue
        cid = c.get('code', '')
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            conflicts.append(c)
        elif not cid:
            conflicts.append(c)
    inspirations = sp_inspirations + [e for e in wf_conflicts if e.get('row_type') == 'inspiration']

    selected = []
    for code in codes:
        norm = normalize(code)
        found = [e for e in all_entries if normalize(e.get('raw_code', '')) == norm]
        if found:
            selected.append(found[0])
        else:
            selected.append({
                'code': file_to_doc(code),
                'raw_code': code,
                'name': '⚠️ 未在索引中找到',
                'desc': '该编码在世界索引中没有对应条目，可能存在未创建内容或编码错误',
                'file': '',
                'pros': '',
                'cons': '',
                'priority': '',
                'status': '',
                'type': '',
                'row_type': 'entity'
            })

    # 查找关联编码（通过冲突表）
    related_codes = set()
    for s in selected:
        norm = normalize(s['raw_code'])
        for c in conflicts:
            raw_a = normalize(c.get('raw_code', ''))
            raw_b = normalize(c.get('conflict_b', ''))
            if raw_a == norm and raw_b and raw_b != norm:
                related_codes.add(raw_b)
            elif raw_b == norm and raw_a and raw_a != norm:
                related_codes.add(raw_a)

    # 查找相关灵感种子
    related_inspirations = []
    for ins in inspirations:
        ins_code = normalize(ins.get('raw_code', ''))
        for s in selected:
            if ins_code == normalize(s['raw_code']):
                related_inspirations.append(ins)

    # ===== 输出 =====
    print('# 写作信息包')
    print()
    print(f'> 模式：写作模式')
    print(f'> 本章涉及编码：{", ".join(file_to_doc(c) for c in codes)}')
    print()

    # 1. 本章实体摘要（一级加载，轻量）
    print('## 一、本章涉及实体')
    print()
    for s in selected:
        status_icon = ''
        if '❌' in s.get('status', '') or '待' in s.get('status', ''):
            status_icon = ' ❌待创建'
        elif '✅' in s.get('status', ''):
            status_icon = ' ✅'
        print(f'- **[{s["code"]}]** {s["name"]}**{status_icon}')
        if s.get('desc'):
            print(f'  - {s["desc"]}')
        if s.get('pros'):
            print(f'  - 优点：{s["pros"]}')
        if s.get('cons'):
            print(f'  - 缺点：{s["cons"]}')
        print()

    # 2. 全量索引表（让AI知道世界全貌）
    print('## 二、全量索引表（世界全貌参考）')
    print()
    print(format_index_summary(all_entries))
    print()

    # 3. 相关冲突（一句话摘要）
    print('## 三、本章相关冲突')
    print()
    conflict_str = format_conflict_summary(conflicts, [s['raw_code'] for s in selected], all_entries)
    print(conflict_str)
    print()

    # 4. 关联实体（需关注但不加载详情）
    if related_codes:
        print('## 四、关联实体（本章可能涉及，需关注）')
        print()
        for rc in related_codes:
            match = [e for e in all_entries if normalize(e.get('raw_code', '')) == normalize(rc)]
            if match:
                m = match[0]
                print(f'- **[{m["code"]}]** {m["name"]}：{m["desc"]}')
            else:
                print(f'- **{file_to_doc(rc)}**：索引中未找到')
        print()
        print(f'> 如剧情涉及以上实体，可追加查询：`python query.py --mode=write --codes={",".join(list(related_codes))}`')
        print()

    # 5. 相关灵感种子
    if related_inspirations:
        print('## 五、相关灵感种子')
        print()
        for ins in related_inspirations:
            print(f'- **{ins["code"]}** {ins["desc"]}')
        print()

    # 6. 词条表（按关键词过滤）
    # 提取涉及实体名称中的关键词用于过滤
    print('## 六、词条表')
    print()
    print(format_lexicon(lexicon))
    print()

    # 7. 可深入查询
    print('## 七、可深入查询')
    print()
    if args.deep:
        print('> 🔍 已开启 --deep 模式，以下为加载全文的实体：')
        print()
        for s in selected:
            has_detail = s.get('file') and s['file'] != '？' and '❌' not in s.get('status', '')
            if has_detail:
                file_path = find_file_by_encoding(s['raw_code'])
                if file_path:
                    print(f'### [{s["code"]}] {s["name"]} — 全文')
                    print()
                    print(load_entity_detail(file_path))
                    print()
    else:
        print('以下编码在本信息包中只有一句话摘要，如剧情需要深入了解，可请求加载全文：')
        print()
        for s in selected:
            has_detail = s.get('file') and s['file'] != '？' and '❌' not in s.get('status', '')
            print(f'- **[{s["code"]}]** {s["name"]} {"→ 有详细文件" if has_detail else "→ 未创建详细文件"}')
        print()
        print(f'> 如需加载全文，追加 --deep 参数：`python query.py --mode=write --codes={args.codes} --deep`')

# ============================================================
#  核心功能：纯索引模式
# ============================================================

def mode_index(args):
    """纯索引模式：按层级分层输出"""
    all_entries = load_all_index_entries()

    # 按层级分组
    layers = {
        '世界核心设定': [],
        '地区': [],
        '地区设定': [],
        '种族': [],
        '种族设定': [],
        '能力': [],
        '人物': [],
        '质疑': [],
    }

    for e in all_entries:
        code = e.get('raw_code', '')
        norm = normalize(code)
        name = e.get('name', '')
        # 跳过没有名字的条目（通常是质疑文件中的引用编码）
        if not name:
            continue

        if norm.startswith('00世'):
            layers['世界核心设定'].append(e)
        elif re.match(r'^\d{2}$', norm):
            layers['地区'].append(e)
        elif re.match(r'^\d{2}地\d{2}$', norm):
            layers['地区设定'].append(e)
        elif re.match(r'^\d{2}-\d{2}$', norm):
            layers['种族'].append(e)
        elif re.match(r'^\d{2}-\d{2}种\d{2}$', norm):
            layers['种族设定'].append(e)
        elif re.match(r'^\d{2}-\d{2}能\d{2}$', norm):
            layers['能力'].append(e)
        elif re.match(r'^\d{2}人\d{2}$|\d{2}-\d{2}人\d{2}$', norm):
            layers['人物'].append(e)
        elif '疑' in norm:
            layers['质疑'].append(e)

    print('# 世界观全量索引（按层级）')
    print()
    print('> 信息隔离：每层索引只展示本层和下一层信息')
    print()

    for layer_name, entries in layers.items():
        if not entries:
            continue
        print(f'## {layer_name}')
        print()
        for e in entries:
            code = e.get('code', e.get('raw_code', ''))
            name = e.get('name', '')
            desc = e.get('desc', '')
            status = e.get('status', '')
            file = e.get('file', '')
            status_tag = f' [{status}]' if status else ''
            if file and file != '？':
                file_tag = f' → `{file}`'
            elif file == '？':
                file_tag = ' → ❌ 待创建'
            line = f'- **[{code}]** {name}'
            if desc:
                line += f'：{desc}'
            line += status_tag
            if file and file != '？':
                line += f' → `{file}`'
            elif file == '？':
                line += ' → ❌ 待创建'
            print(line)
        print()

    total = len(all_entries)
    active = sum(1 for v in layers.values() for e in v)
    print('---')
    print(f'> 共 {total} 条索引，覆盖 {sum(1 for v in layers.values() if v)} 个层级')

# ============================================================
#  核心功能：冲突查询模式
# ============================================================

def mode_conflict(args):
    """冲突查询"""
    wf_conflicts = load_conflict_entries()  # World_Conflict.md（无编码列）
    sp_entries = load_inspiration_entries()  # 灵感库/Index.md（有编码列）
    all_entries = load_all_index_entries()

    # 灵感库中的条目按 row_type 分类
    sp_conflicts = [e for e in sp_entries if e.get('row_type') in ('conflict', 'entity') and e.get('name')]
    sp_inspirations = [e for e in sp_entries if e.get('row_type') == 'inspiration']
    wf_inspirations = [e for e in wf_conflicts if e.get('row_type') == 'inspiration']

    # 合并冲突：优先用灵感库（有编码列），World_Conflict作为补充
    # 按ID去重
    seen_ids = set()
    all_conflicts = []
    for c in sp_conflicts + wf_conflicts:
        if c.get('row_type') != 'conflict':
            continue
        cid = c.get('code', '')
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            all_conflicts.append(c)
        elif not cid:
            all_conflicts.append(c)

    # 合并灵感种子
    all_inspirations = sp_inspirations + wf_inspirations

    print('# 冲突与灵感库')
    print()

    if args.all or not args.codes:
        print('## 全量冲突表')
        print()
        print(format_conflict_summary(all_conflicts))
    else:
        codes = [c.strip() for c in args.codes.split(',')]
        print(f'## 编码 {", ".join(codes)} 相关冲突')
        print()
        print(format_conflict_summary(all_conflicts, codes, all_entries))

    # 灵感种子
    if all_inspirations:
        print()
        print('## 灵感种子')
        print()
        for ins in all_inspirations:
            if ins.get('name') and ins.get('desc'):
                ins_code = ins.get('code', '')
                if args.codes and not args.all:
                    # 按编码过滤灵感种子
                    code_set = {normalize(c) for c in args.codes.split(',')}
                    ins_raw = ins.get('raw_code', '')
                    if normalize(ins_raw) not in code_set and ins_code not in set(args.codes.split(',')):
                        continue
                print(f'- **{ins_code}** {ins["name"]}：{ins["desc"]}')
            elif ins.get('desc'):
                ins_code = ins.get('code', '')
                if args.codes and not args.all:
                    code_set = {normalize(c) for c in args.codes.split(',')}
                    ins_raw = ins.get('raw_code', '')
                    if normalize(ins_raw) not in code_set and ins_code not in set(args.codes.split(',')):
                        continue
                print(f'- **{ins_code}** {ins["desc"]}')

    # 需求池
    demands = [e for e in wf_conflicts if e.get('row_type') == 'demand']
    if demands:
        print()
        print('## 需求池')
        print()
        for d in demands:
            d_code = d.get('raw_code', d.get('code', ''))
            print(f'- **{d.get("code", "")}** [{d_code}] {d.get("name", "")}：{d.get("desc", "")}')



# ============================================================
#  核心功能：直接读取文件
# ============================================================

def mode_read(args):
    """按编码直接读取文件内容"""
    if not args.codes:
        print('请指定 --codes=编码')
        return

    codes = [c.strip() for c in args.codes.split(',')]
    all_entries = load_all_index_entries()

    for code in codes:
        norm = normalize(code)
        files_found = []

        # 1. 收集所有匹配的 .md 文件
        for md in WORLD_ROOT.rglob('*.md'):
            if '.Secret' in md.name:
                continue
            # 匹配文件名中包含编码的文件
            stem = md.stem  # 去掉 .md
            parts = stem.split('_')
            if parts and parts[0] == norm:
                files_found.append(md)

        if files_found:
            print(f'# [{code}] — 找到 {len(files_found)} 个文件')
            print()
            for f in files_found:
                print(f'## {f.stem}')
                print(f'> {f.relative_to(ROOT)}')
                print()
                print(f.read_text(encoding='utf-8'))
                print('---')
                print()
        else:
            # 2. 尝试在 Index 中查找条目信息
            found = [e for e in all_entries if normalize(e.get('raw_code', '')) == norm or e.get('raw_code', '') == code]
            if found:
                e = found[0]
                print(f'# [{e["code"]}] {e["name"]}')
                if e.get('desc'):
                    print(f'  {e["desc"]}')
                if e.get('pros') or e.get('cons'):
                    print(f'  优点：{e.get("pros", "")} ｜ 缺点：{e.get("cons", "")}')
                print(f'  ⚠️ 无详细文件')
            else:
                print(f'⚠️ 编码 {code} 未找到对应文件')
            print()

# ============================================================
#  核心功能：质疑链表查询
# ============================================================

def _load_chain_files() -> list[dict]:
    """加载所有质疑_链表.md 文件"""
    chains = []
    for chain_file in WORLD_ROOT.rglob('质疑_链表.md'):
        content = chain_file.read_text(encoding='utf-8')
        # 解析链表注册表
        lines = content.split('\n')
        in_table = False
        headers = []
        for line in lines:
            line = line.strip()
            if '|' in line and 'Q编号' in line:
                in_table = True
                headers = [h.strip() for h in line.split('|') if h.strip()]
                continue
            if in_table and re.match(r'^\|[\s\-:|]+\|$', line):
                continue
            if in_table and line.startswith('|'):
                cells = [c.strip() for c in line.split('|') if c.strip()]
                if len(cells) >= 4:
                    row = {}
                    for j, h in enumerate(headers):
                        row[h] = cells[j] if j < len(cells) else ''
                    row['_source'] = str(chain_file.relative_to(ROOT))
                    chains.append(row)
            elif in_table and not line.startswith('|'):
                in_table = False
    return chains

def mode_chain(args):
    """质疑链表查询：回溯质疑链条"""
    chains = _load_chain_files()
    if not chains:
        print('⚠️ 未找到质疑_链表.md 文件')
        return

    print('# 质疑链表查询')
    print()

    if args.all:
        # 输出全量链表
        print('## 全量链表注册表')
        print()
        for c in chains:
            qid = c.get('Q编号', '')
            source = c.get('来源', '')
            derived = c.get('衍生', '')
            level = c.get('层级', '')
            desc = c.get('一句话索引', '')
            status = c.get('状态', '')
            print(f'- **{qid}** [{level}] {desc}')
            print(f'  - 来源：{source}')
            print(f'  - 衍生：{derived or "—"}')
            print(f'  - 状态：{status}')
            print(f'  - 文件：{c.get("_source", "")}')
            print()
    elif args.codes:
        # 指定 Q 编号回溯
        qids = [c.strip().upper() for c in args.codes.split(',')]
        for qid in qids:
            print(f'## {qid} 回溯链路')
            print()
            # 向上追溯（沿来源列）
            chain_up = [qid]
            current = qid
            visited = set()
            while True:
                visited.add(current)
                found = [c for c in chains if c.get('Q编号', '').upper() == current]
                if not found:
                    break
                src = found[0].get('来源', '')
                if not src or src == '根' or src in visited:
                    if src == '根':
                        chain_up.append('根质疑')
                    break
                # 处理多源（Q09+Q10 格式）
                parents = [p.strip() for p in src.split('+')]
                chain_up.append(src)
                current = parents[0]  # 追溯第一个父级
            print('### 向上回溯（来源链）')
            print()
            for i, q in enumerate(reversed(chain_up)):
                if q == '根质疑':
                    print(f'  {"  " * i}⬆ **根质疑**')
                else:
                    match = [c for c in chains if c.get('Q编号', '').upper() == q.upper()]
                    desc = match[0].get('一句话索引', '') if match else ''
                    print(f'  {"  " * i}⬆ **{q}** {desc}')
            print()
            # 向下查看（衍生链）
            found = [c for c in chains if c.get('Q编号', '').upper() == qid]
            if found:
                derived = found[0].get('衍生', '')
                if derived and derived != '—':
                    print('### 向下衍生（子级链）')
                    print()
                    children = [d.strip() for d in derived.split(',')]
                    for child in children:
                        child = child.strip()
                        match = [c for c in chains if c.get('Q编号', '').upper() == child.upper()]
                        if match:
                            desc = match[0].get('一句话索引', '')
                            level = match[0].get('层级', '')
                            print(f'  ⬇ **{child}** [{level}] {desc}')
                        else:
                            print(f'  ⬇ **{child}** (未在链表中找到)')
                    print()
            print('---')
            print()
    else:
        print('请指定 --codes=Q32 或 --all')

# ============================================================
#  核心功能：网站同步模式
# ============================================================

def mode_syncweb(args):
    """扫描文件系统，自动更新 index.html 的文件树"""
    ROOT_DIR = ROOT
    INDEX_HTML = ROOT_DIR / "index.html"

    # ---- 扫描文件系统，构建树结构 ----
    def scan_dir(path: Path, relative_to: Path) -> list:
        """扫描目录，返回排序后的节点列表"""
        nodes = []
        try:
            items = list(path.iterdir())
        except PermissionError:
            return nodes

        # 过滤隐藏文件（除了 .Secret.md）和非 md/html/txt 文件
        def should_include(p: Path) -> bool:
            if p.name.startswith('.') and 'Secret' not in p.name:
                return False
            if p.name in ('.htaccess', '.user.ini', '404.html'):
                return False
            if p.is_dir():
                return True
            # 只保留 .md, .html, .txt
            return p.suffix in ('.md', '.html', '.txt')

        items = [p for p in items if should_include(p)]

        folders = sorted([p for p in items if p.is_dir()], key=lambda p: p.name)
        files = sorted([p for p in items if not p.is_dir()], key=lambda p: p.name)

        # 文件排序：Index → Settings → Conflict → Lexicon → 其他按编码
        def file_key(p: Path):
            name = p.stem
            if name.endswith('_Index') or name == 'Index':
                return (0, name)
            if name.endswith('_Settings') or 'Settings' in name:
                return (1, name)
            if name.endswith('_Conflict') or 'Conflict' in name:
                return (2, name)
            if 'Lexicon' in name:
                return (3, name)
            if name.startswith('质疑_'):
                return (4, name)
            return (5, name)

        files.sort(key=file_key)

        for f in files:
            rel = str(f.relative_to(ROOT_DIR)).replace('\\', '/')
            node = {'name': f.name, 'type': 'file', 'path': rel}
            # Secret 文件标记
            if f.name.startswith('.'):
                node['secret'] = True
            # 提取编码
            parts = f.stem.split('_')
            if parts and re.match(r'^\d{2}', parts[0]):
                node['enc'] = parts[0]
            nodes.append(node)

        for d in folders:
            display = f'📁 {d.name}/'
            children = scan_dir(d, relative_to)
            if children:
                nodes.append({
                    'name': display,
                    'type': 'folder',
                    'open': True if d.name in ('Regions', '云鼎洲', '铸灵族', 'Abilities', 'Characters') else False,
                    'children': children
                })
        return nodes

    # 构建 World_Name 树
    world_children = scan_dir(WORLD_ROOT, ROOT_DIR)

    # 构建顶层树（包含灵感库、材料库、日志、参考文档）
    top_nodes = []
    # 灵感库
    insp_dir = ROOT_DIR / '灵感库'
    if insp_dir.exists():
        insp_children = scan_dir(insp_dir, ROOT_DIR)
        top_nodes.append({'name': '📁 灵感库/', 'type': 'folder', 'children': insp_children})

    # 材料库
    mat_dir = ROOT_DIR / '材料库'
    if mat_dir.exists():
        mat_children = scan_dir(mat_dir, ROOT_DIR)
        top_nodes.append({'name': '📁 材料库/', 'type': 'folder', 'children': mat_children})

    # 日志
    log_dir = ROOT_DIR / '日志'
    if log_dir.exists():
        log_children = scan_dir(log_dir, ROOT_DIR)
        top_nodes.append({'name': '📁 日志/', 'type': 'folder', 'open': True, 'children': log_children})

    # 顶层参考文件
    ref_files = ['00_世界编码系统.md', '00_世界工程结构.md', '00_文件管理Skill.md',
                 '00_查询脚本_需求规格.md', '00_查询脚本_原理文档.md',
                 '给创客.txt', '逻辑解读.md', '模板.txt', '世界工程结构.md']
    for ref in ref_files:
        rp = ROOT_DIR / ref
        if rp.exists():
            node = {'name': ref, 'type': 'file', 'path': ref}
            if ref.endswith('.txt'):
                node['name'] = f'📄 {ref}'
            top_nodes.append(node)

    tree = {
        'name': '🌏 世界观',
        'type': 'folder',
        'open': True,
        'children': world_children + top_nodes
    }

    # ---- 生成 JS 代码 ----
    import json

    def node_to_js(node, indent=0):
        """递归生成 JS 对象字面量"""
        sp = ' ' * (indent + 2)
        sp1 = ' ' * (indent + 4)
        parts = []
        parts.append('{')
        parts.append(f'{sp1}name: {json.dumps(node["name"], ensure_ascii=False)},')
        parts.append(f'{sp1}type: {json.dumps(node["type"], ensure_ascii=False)},')
        if node.get('open'):
            parts.append(f'{sp1}open: true,')
        if node.get('path'):
            parts.append(f'{sp1}path: {json.dumps(node["path"], ensure_ascii=False)},')
        if node.get('enc'):
            parts.append(f'{sp1}enc: {json.dumps(node["enc"], ensure_ascii=False)},')
        if node.get('secret'):
            parts.append(f'{sp1}secret: true,')
        if 'children' in node:
            child_parts = [node_to_js(c, indent + 4) for c in node['children']]
            children_str = ',\n'.join(child_parts)
            parts.append(f'{sp1}children: [\n{children_str}\n{sp1}]')
        else:
            # 移除最后一个逗号
            if parts[-1].endswith(','):
                parts[-1] = parts[-1][:-1]
        parts.append(sp + '}')
        return '\n'.join(parts)

    tree_js = node_to_js(tree, 0)
    new_filetree = f'const fileTree = {tree_js};'

    # ---- 替换 index.html ----
    if not INDEX_HTML.exists():
        print('❌ index.html 未找到')
        return

    content = INDEX_HTML.read_text(encoding='utf-8')

    # 用字符串替换 fileTree 块（brace-counting）
    marker = 'const fileTree'
    idx_start = content.find(marker)
    if idx_start >= 0:
        depth = 0
        in_str = False
        esc = False
        end_idx = -1
        for i in range(idx_start, len(content)):
            ch = content[i]
            if esc: esc = False; continue
            if ch == chr(92): esc = True; continue
            if ch == chr(34): in_str = not in_str; continue
            if in_str: continue
            if ch == '{': depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    rest = content[i+1:i+5].lstrip()
                    if rest.startswith(';'):
                        end_idx = i + 1 + content[i+1:i+5].find(';') + 1
                        break
        if end_idx > 0:
            new_content = content[:idx_start] + new_filetree + chr(10) + content[end_idx:]
            INDEX_HTML.write_text(new_content, encoding='utf-8')
            print('✅ index.html 文件树已同步')
        else:
            print('❌ 未找到 fileTree 结尾')
    else:
        print('❌ 未找到 fileTree 定义')
# ============================================================
#  工具功能：写工作日志
# ============================================================

def mode_log(args):
    """写入工作日志，按时间倒序，最新在上"""
    from datetime import datetime

    if not args.msg:
        print('❌ 日志模式需要 --msg "日志内容"')
        sys.exit(1)

    now = datetime.now()
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H:%M')
    action = args.action or '工作记录'

    entry = f'\n### [{time_str}] {action}\n\n{args.msg}\n'

    if LOG_FILE.exists():
        content = LOG_FILE.read_text(encoding='utf-8')
        # 查找今天的日期标题
        today_header = f'## {date_str}'
        idx = content.find(today_header)
        if idx >= 0:
            # 找到今天章节的结束位置（下一个 ## 之前，或文件末尾）
            next_section = re.search(r'\n## \d{4}-\d{2}-\d{2}', content[idx + len(today_header):])
            if next_section:
                insert_pos = idx + len(today_header) + next_section.start()
            else:
                insert_pos = len(content)
            new_content = content[:insert_pos] + entry + content[insert_pos:]
        else:
            # 没有今天的章节，在第一个 ## 日期标题前插入新日期章节
            first_date = re.search(r'\n## \d{4}-\d{2}-\d{2}', content)
            if first_date:
                insert_pos = first_date.start()
                new_content = content[:insert_pos] + f'\n## {date_str}\n{entry}\n---\n' + content[insert_pos:]
            else:
                # 文件没有日期章节，追加在文件末尾
                new_content = content.rstrip() + f'\n\n## {date_str}\n{entry}\n'
    else:
        new_content = f'# 工作日志\n\n> 按时间倒序排列，最新在上。每次工作后必须更新。\n\n---\n\n## {date_str}\n{entry}\n'

    LOG_FILE.write_text(new_content, encoding='utf-8')
    print(f'✅ 日志已写入：{date_str} [{time_str}] {action}')


def main():
    parser = argparse.ArgumentParser(
        description='世界观查询脚本 — 设定库与AI之间的唯一入口',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python query.py --mode=write --codes=01-01-01人,01-00-01人
  python query.py --mode=write --codes=01-01-01人 --deep
  python query.py --mode=setting --layer=人物 --count=3
  python query.py --mode=setting --codes=01-01-01人,01-01-04能
  python query.py --mode=lottery
  python query.py --mode=index
  python query.py --mode=conflict --all
  python query.py --mode=conflict --codes=01-01-01人
  python query.py --mode=chain --codes=Q32
  python query.py --mode=chain --all
  python query.py --mode=syncweb
  python query.py --mode=log --action="质疑轮" --msg="完成Q67-Q90质疑，新增6个设定"
        """
    )
    parser.add_argument('--mode', required=True,
                        choices=['write', 'setting', 'lottery', 'index', 'conflict', 'chain', 'read', 'syncweb', 'log'],
                        help='查询模式')
    parser.add_argument('--codes', type=str, default=None,
                        help='编码列表，逗号分隔。例：01-01-01人,01-00-01人 或 Q32,Q11')
    parser.add_argument('--layer', type=str, default=None,
                        choices=['世界观', '地区', '种族', '能力', '人物', '地区设定'],
                        help='设定模式下的层级过滤')
    parser.add_argument('--count', type=int, default=3,
                        help='设定模式下随机抽取的数量（默认3）')
    parser.add_argument('--all', action='store_true',
                        help='冲突/链表模式下输出全量')
    parser.add_argument('--deep', action='store_true',
                        help='写作模式下加载Settings全文（默认不加载）')
    parser.add_argument('--msg', type=str, default=None,
                        help='日志模式下的日志内容')
    parser.add_argument('--action', type=str, default=None,
                        help='日志模式下的操作类型标签')

    args = parser.parse_args()

    # lottery 是 setting 的简写
    if args.mode == 'lottery':
        args.mode = 'setting'

    if args.mode == 'write':
        mode_write(args)
    elif args.mode == 'setting':
        mode_setting(args)
    elif args.mode == 'index':
        mode_index(args)
    elif args.mode == 'conflict':
        mode_conflict(args)
    elif args.mode == 'chain':
        mode_chain(args)
    elif args.mode == 'read':
        mode_read(args)
    elif args.mode == 'syncweb':
        mode_syncweb(args)
    elif args.mode == 'log':
        mode_log(args)

if __name__ == '__main__':
    main()
