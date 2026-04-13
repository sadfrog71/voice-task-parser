#!/usr/bin/env python3
"""
Voice Task Parser — Typeless 优化版

基于 Typeless 设计思路优化：
- 统一核心结构，所有字段可选
- 人员/时间列表化，不预设角色
- 任务特性推断 + 推荐类型（非强制）
- 保留原版的精确解析逻辑

兼容模式：支持原版输出和 Typeless 输出
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

# 人员数据库路径
DB_PATH = Path.home() / ".openclaw/skills/voice-task-parser/supervisor_db.json"

# ============ 原版正则模式（保持不变）============

PERSON_PATTERNS = [
    r"要求\s*[^\s]{0,10}?\s*([\u4e00-\u9fa5]{2,4})(?:负责|在|完成|提交|每天|每周|每月|执行|跟进)",
    r"安排\s*[^\s]{0,10}?\s*([\u4e00-\u9fa5]{2,4})(?:负责|在|完成|提交|每天|每周|每月|执行|跟进)",
    r"由\s*([\u4e00-\u9fa5]{2,4})(?:负责|完成|执行|跟进)",
    r"([\u4e00-\u9fa5]{2,4})(?:\s*负责)",
    r"([\u4e00-\u9fa5]{2,4})(?:\s*执行)",
    r"([\u4e00-\u9fa5]{2,4})(?:\s*跟进)",
    r"([\u4e00-\u9fa5]{2,4})(?:\s*在\s*\d+月)",
    r"([\u4e00-\u9fa5]{2,4})(?:\s*提交)",
]

NODE_PATTERNS = [
    (r"第一阶段[：:：]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"第二阶段[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"第三阶段[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"第一步[：:：]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"第二步[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"第三步[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"节点一[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"节点二[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
    (r"节点三[：:＝]?\s*(.{3,40}?)(?:[，,。；(]|$)", 1),
]

SUPERVISION_KEYWORDS = [
    "跟进", "监控", "追踪", "阶段性", "分解", "拆解",
    "第一阶段", "第二阶段", "第三阶段",
    "第一步", "第二步", "第三步",
    "节点一", "节点二", "节点三",
]

PROJECT_SUFFIX = ("系统", "平台", "模块", "软件", "产品", "工具")


# ============ 数据库操作（原版）============

def load_db() -> dict:
    """加载人员数据库，如果不存在则创建示例数据。"""
    if not DB_PATH.exists():
        sample = {
            "人员清单": [
                {"姓名": "马跃", "部门": "平行数字科技", "角色": ["归属人", "督办人"]},
                {"姓名": "李明", "部门": "技术部", "角色": ["归属人"]},
                {"姓名": "王芳", "部门": "产品部", "角色": ["归属人", "督办人"]},
            ]
        }
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        DB_PATH.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        return sample
    return json.loads(DB_PATH.read_text(encoding="utf-8"))


def match_person(name: str, db: dict) -> Optional[Dict]:
    """
    从数据库中匹配人员，返回完整信息
    """
    if not name:
        return None
    
    name = name.strip()
    
    # 精确匹配
    for p in db.get("人员清单", []):
        if p.get("姓名") == name:
            return p
    
    # 模糊包含匹配
    for p in db.get("人员清单", []):
        if name in p.get("姓名", "") or p.get("姓名", "") in name:
            return p
    
    return None


# ============ Typeless 核心：提取所有特征（不预设用途）============

def extract_all_features(text: str, db: dict) -> Dict[str, Any]:
    """
    Typeless 核心：提取所有可能的特征，不做强制分类
    """
    features = {
        "主题": extract_theme(text),
        "描述": text.strip(),
        "人员": extract_all_persons(text, db),
        "时间": extract_all_dates(text),
        "节点": extract_nodes_typeless(text),
        "重复": parse_recurrence(text),
        "标签": extract_tags(text),
    }
    return features


def clean_person_name(name: str) -> str:
    """清理人名中的常见动词后缀"""
    suffixes = ["牵头", "负责", "执行", "跟进", "主导", "协调", "审核", "监督", "完成", "提交"]
    for suffix in suffixes:
        if name.endswith(suffix):
            name = name[:-len(suffix)]
            break
    return name.strip()


def extract_all_persons(text: str, db: dict) -> List[Dict]:
    """
    Typeless：提取所有人员，返回列表，不强制区分归属人/督办人
    角色通过上下文推断
    """
    persons = []
    seen_names = set()
    
    for pattern in PERSON_PATTERNS:
        for match in re.finditer(pattern, text):
            name = match.group(1).strip()
            name = clean_person_name(name)
            
            if name and name not in seen_names and len(name) >= 2:
                seen_names.add(name)
                
                # 匹配数据库
                db_person = match_person(name, db)
                
                # 推断角色
                context = text[max(0, match.start()-10):min(len(text), match.end()+10)]
                inferred_role = infer_role_from_context(context)
                
                person = {
                    "姓名": name,
                    "匹配结果": db_person.get("姓名") if db_person else None,
                    "部门": db_person.get("部门") if db_person else None,
                    "匹配": db_person is not None,
                    "可能角色": inferred_role,
                    "上下文": context,
                    "原文位置": {"start": match.start(), "end": match.end()}
                }
                persons.append(person)
    
    return persons


def infer_role_from_context(context: str) -> Optional[str]:
    """根据上下文推断人员角色"""
    context_lower = context.lower()
    
    # 提取人名附近的关键词（人名通常在上下文中间）
    # 优先级：协调 > 监督 > 执行（协调和监督更特殊）
    if any(kw in context_lower for kw in ["协调", "牵头", "主导", "组织"]):
        return "协调者"
    elif any(kw in context_lower for kw in ["跟进", "监督", "督办", "审核", "监控"]):
        return "监督者"
    elif any(kw in context_lower for kw in ["负责", "完成", "执行", "处理", "开发", "提交", "检查"]):
        return "执行者"
    
    return "执行者"  # 默认执行者


def extract_all_dates(text: str) -> List[Dict]:
    """
    Typeless：提取所有日期及其上下文，不预设是截止还是节点
    """
    dates = []
    
    patterns = [
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日",
         lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"),
        (r"(\d{1,2})月(\d{1,2})日",
         lambda m: f"{datetime.now().year}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"),
        (r"(\d{4})-(\d{2})-(\d{2})", 
         lambda m: f"{m.group(1)}-{m.group(2)}-{m.group(3)}"),
        (r"(\d{4})/(\d{1,2})/(\d{1,2})",
         lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"),
    ]
    
    for pattern, formatter in patterns:
        for match in re.finditer(pattern, text):
            try:
                date_str = formatter(match)
                context = text[max(0, match.start()-15):min(len(text), match.end()+15)]
                
                dates.append({
                    "日期": date_str,
                    "原文": match.group(),
                    "上下文": context,
                    "可能含义": infer_date_purpose(context),
                    "位置": {"start": match.start(), "end": match.end()}
                })
            except (ValueError, IndexError):
                continue
    
    return dates


def infer_date_purpose(context: str) -> Optional[str]:
    """推断日期的用途"""
    context = context.lower()
    
    if any(kw in context for kw in ["前完成", "前交付", "前提交", "截止", "到期"]):
        return "截止"
    elif any(kw in context for kw in ["阶段", "节点", "里程碑", "检查", "验收"]):
        return "节点"
    elif any(kw in context for kw in ["开始", "启动", "着手"]):
        return "开始"
    
    return "其他"


def extract_nodes_typeless(text: str) -> List[Dict]:
    """
    Typeless：提取节点，不强制绑定时间
    时间通过位置关联
    """
    nodes = []
    seen = set()
    
    for pattern, _ in NODE_PATTERNS:
        for match in re.finditer(pattern, text):
            label = match.group(1).strip()
            label = re.sub(r"[。，,；；]$", "", label)
            
            if label and label not in seen and len(label) > 2:
                seen.add(label)
                
                nodes.append({
                    "名称": label,
                    "原文位置": {"start": match.start(), "end": match.end()},
                    "描述": label,
                })
    
    return nodes


def associate_dates_with_nodes(nodes: List[Dict], dates: List[Dict], text: str) -> List[Dict]:
    """
    根据位置将日期关联到节点
    策略：
    1. 首先检查节点文本本身是否包含日期
    2. 如果没有，查找节点之后最近的时间（不重复分配）
    """
    if not nodes or not dates:
        return nodes
    
    # 复制日期列表，避免重复分配
    available_dates = dates.copy()
    
    for i, node in enumerate(nodes):
        node_start = node["原文位置"]["start"]
        node_end = node["原文位置"]["end"]
        
        # 1. 首先检查节点文本本身是否包含日期
        for date in available_dates:
            date_pos = date["位置"]["start"]
            if node_start <= date_pos <= node_end:
                node["关联时间"] = date
                available_dates.remove(date)
                break
        else:
            # 2. 查找节点之后最近的时间（不与前面节点重叠）
            closest_date = None
            min_distance = float('inf')
            
            # 确定时间范围上限（下一个节点的开始位置，或文本结尾）
            if i + 1 < len(nodes):
                next_node_start = nodes[i + 1]["原文位置"]["start"]
            else:
                next_node_start = len(text)
            
            for date in available_dates:
                date_pos = date["位置"]["start"]
                # 日期必须在当前节点之后、下一个节点之前
                if node_end <= date_pos < next_node_start:
                    distance = date_pos - node_end
                    if distance < min_distance:
                        min_distance = distance
                        closest_date = date
            
            if closest_date:
                node["关联时间"] = closest_date
                available_dates.remove(closest_date)
            else:
                node["关联时间"] = None
    
    return nodes


# ============ 原版解析函数（保持不变）============

def parse_deadline(text: str) -> Optional[str]:
    """从文本中提取截止时间，返回 YYYY-MM-DD 格式。"""
    patterns = [
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日",
         lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"),
        (r"(\d{1,2})月(\d{1,2})日",
         lambda m: f"{datetime.now().year}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"),
        (r"(\d{4})-(\d{2})-(\d{2})", 
         lambda m: f"{m.group(1)}-{m.group(2)}-{m.group(3)}"),
        (r"(\d{4})/(\d{1,2})/(\d{1,2})",
         lambda m: f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"),
    ]
    
    for pattern, formatter in patterns:
        m = re.search(pattern, text)
        if m:
            try:
                return formatter(m)
            except (ValueError, IndexError):
                continue
    
    return None


def parse_recurrence(text: str) -> Optional[str]:
    """解析重复设置。"""
    if "一次" in text or "一次性" in text:
        return "一次性任务"
    if "每天" in text:
        return "每天"
    if "每周" in text or ("周" in text and re.search(r"\d+月", text) is None):
        return "每周"
    if "每月" in text or (re.search(r"\d+月\d+日", text) is None and "月" in text and "日" not in text):
        return "每月"
    if "循环" in text or "重复" in text or "定期" in text:
        return "周期性任务"
    
    return None


def classify_task(text: str) -> str:
    """判断任务类型（原版逻辑）"""
    if "一次" in text and "阶段" not in text and "节点" not in text:
        return "日常循环任务"
    
    for kw in SUPERVISION_KEYWORDS:
        if kw in text:
            return "督办任务"
    
    for m in re.finditer(r"督办(?!" + "|".join(PROJECT_SUFFIX) + r")", text):
        return "督办任务"
    
    routine_kw = ["循环", "每日", "每周", "每月", "定期", "常规"]
    for kw in routine_kw:
        if kw in text:
            return "日常循环任务"
    
    return "日常循环任务"


def extract_theme(text: str) -> Optional[str]:
    """抽取任务主题，优先取动作词后的名词短语。"""
    # 优先匹配：动作词 + 项目名
    # 排除常见的动作词本身
    m = re.search(r"(?:完成|开发|推进|负责|落实|做好)\s*的?\s*([\u4e00-\u9fa5]{2,20}?(?:项目|系统|平台|任务|工作|方案|计划))", text)
    if m:
        theme = m.group(1).strip()
        if len(theme) >= 3:
            return theme
    
    # 其次匹配：项目/系统/平台名称
    m = re.search(r"([\u4e00-\u9fa5]{2,20}?(?:项目|系统|平台|任务|工作))", text)
    if m:
        theme = m.group(1).strip()
        if len(theme) >= 3:
            return theme
    
    # 兜底：取前30个有效字符（排除标点和数字）
    cleaned = re.sub(r"[，,。；;！!？?\d]", "", text.strip())
    return cleaned[:30] if cleaned else None


def extract_tags(text: str) -> List[str]:
    """提取任务标签。"""
    tags = []
    tag_keywords = {
        "重点项目": ["重点", "重要", "紧急"],
        "系统开发": ["系统", "开发", "建设", "实施"],
        "日常运维": ["运维", "维护", "检查", "监控"],
    }
    
    for tag, keywords in tag_keywords.items():
        if any(kw in text for kw in keywords):
            tags.append(tag)
    
    return tags


# ============ Typeless 特性推断 ============

def infer_task_characteristics(features: Dict) -> Dict[str, bool]:
    """
    推断任务特性，不强制分类
    """
    text = features["描述"].lower()
    
    return {
        "有明确节点": len(features["节点"]) > 0,
        "需要督办": any(kw in text for kw in SUPERVISION_KEYWORDS) or 
                   bool(re.search(r"督办(?!" + "|".join(PROJECT_SUFFIX) + r")", text)),
        "是周期性": features["重复"] is not None,
        "有明确截止": len([d for d in features["时间"] if d.get("可能含义") == "截止"]) > 0,
        "有明确执行者": any(p.get("可能角色") == "执行者" for p in features["人员"]),
        "有明确监督者": any(p.get("可能角色") == "监督者" for p in features["人员"]),
        "多人员参与": len(features["人员"]) > 1,
    }


def suggest_task_type(characteristics: Dict[str, bool]) -> str:
    """
    推荐任务类型（非强制）
    """
    if characteristics["有明确节点"] and characteristics["需要督办"]:
        return "督办任务"
    elif characteristics["有明确节点"]:
        return "多节点任务"
    elif characteristics["是周期性"]:
        return "周期性任务"
    elif characteristics["需要督办"]:
        return "需督办任务"
    else:
        return "常规任务"


def calculate_confidence(features: Dict) -> float:
    """计算解析置信度"""
    score = 1.0
    
    if not features.get("主题"):
        score -= 0.25
    if not features.get("人员"):
        score -= 0.25
    if not features.get("时间"):
        score -= 0.15
    if not features.get("节点") and not features.get("时间"):
        score -= 0.1
    
    # 人员匹配率
    persons = features.get("人员", [])
    if persons:
        matched_rate = sum(1 for p in persons if p.get("匹配")) / len(persons)
        score -= (1 - matched_rate) * 0.15
    
    return max(0.0, score)


def generate_warnings(features: Dict, characteristics: Dict) -> List[str]:
    """生成警告信息"""
    warnings = []
    
    if not features.get("主题"):
        warnings.append("无法识别任务主题")
    if not features.get("人员"):
        warnings.append("未提取到人员信息")
    elif not characteristics.get("有明确执行者"):
        warnings.append("未识别到明确的执行者")
    if not features.get("时间"):
        warnings.append("未提取到时间节点")
    
    # 未匹配人员
    unmatched = [p["姓名"] for p in features.get("人员", []) if not p.get("匹配")]
    if unmatched:
        warnings.append(f"以下人员未匹配到数据库：{', '.join(unmatched)}")
    
    return warnings


# ============ 主解析函数（Typeless 模式）============

def parse_voice_task_typeless(text: str) -> Dict[str, Any]:
    """
    Typeless 主解析函数
    """
    db = load_db()
    
    # 1. 提取所有特征
    features = extract_all_features(text, db)
    
    # 2. 关联日期和节点
    features["节点"] = associate_dates_with_nodes(
        features["节点"], features["时间"], text
    )
    
    # 3. 推断任务特性
    characteristics = infer_task_characteristics(features)
    
    # 4. 构建 Typeless 输出
    result = {
        "解析结果": {
            "主题": features["主题"],
            "描述": features["描述"],
            "人员": features["人员"],
            "时间": features["时间"],
            "节点": features["节点"],
            "重复": features["重复"],
            "标签": features["标签"],
        },
        "任务特性": characteristics,
        "推荐类型": suggest_task_type(characteristics),
        "置信度": calculate_confidence(features),
        "警告": generate_warnings(features, characteristics),
        "原始文本": text,
    }
    
    return result


# ============ 兼容层：转换为原版格式 ============

def to_legacy_format(typeless_result: Dict) -> Dict:
    """
    将 Typeless 结果转换为原版格式（保持兼容）
    """
    parsed = typeless_result["解析结果"]
    characteristics = typeless_result["任务特性"]
    
    # 确定任务类型（优先使用推荐类型映射）
    suggested = typeless_result["推荐类型"]
    if "督办" in suggested or characteristics["有明确节点"]:
        task_type = "督办任务"
    else:
        task_type = "日常循环任务"
    
    # 提取执行者（第一个执行者）
    assignee = None
    for p in parsed["人员"]:
        if p.get("可能角色") == "执行者":
            assignee = p.get("匹配结果") or p.get("姓名")
            break
    if not assignee and parsed["人员"]:
        assignee = parsed["人员"][0].get("匹配结果") or parsed["人员"][0].get("姓名")
    
    # 提取截止时间（第一个"截止"类型的时间）
    deadline = None
    for d in parsed["时间"]:
        if d.get("可能含义") == "截止":
            deadline = d.get("日期")
            break
    if not deadline and parsed["时间"]:
        deadline = parsed["时间"][0].get("日期")
    
    if task_type == "日常循环任务":
        return {
            "任务类型": "日常循环任务",
            "任务主题": parsed["主题"],
            "任务归属人": assignee,
            "截止时间": deadline,
            "重复设置": parsed["重复"] or "一次性任务",
            "任务描述": parsed["描述"],
        }
    else:
        # 督办任务
        nodes = []
        for i, node in enumerate(parsed["节点"], 1):
            node_date = None
            if node.get("关联时间"):
                node_date = node["关联时间"].get("日期")
            
            nodes.append({
                "节点名称": node["名称"],
                "督办人": None,  # 原版不区分
                "督办时间": node_date,
                "归属人": assignee,
            })
        
        # 如果没有节点，创建一个默认节点
        if not nodes:
            nodes = [{
                "节点名称": parsed["主题"] or parsed["描述"][:50],
                "督办人": None,
                "督办时间": deadline,
                "归属人": assignee,
            }]
        
        return {
            "任务类型": "督办任务",
            "督办主题": parsed["主题"],
            "督办说明": parsed["描述"],
            "任务标签": parsed["标签"],
            "节点任务": nodes,
        }


# ============ 统一入口 ============

def parse_voice_task(text: str, mode: str = "typeless") -> Dict:
    """
    统一入口
    
    Args:
        text: 语音转文字内容
        mode: "typeless" | "legacy" | "both"
    
    Returns:
        根据 mode 返回不同格式
    """
    # 始终先执行 Typeless 解析
    typeless_result = parse_voice_task_typeless(text)
    
    if mode == "typeless":
        return typeless_result
    elif mode == "legacy":
        return to_legacy_format(typeless_result)
    else:  # both
        return {
            "typeless": typeless_result,
            "legacy": to_legacy_format(typeless_result),
        }


def main():
    """命令行入口。"""
    if len(sys.argv) < 2:
        print("用法: python3 voice_task_parser_typeless.py '语音转文字内容' [--mode typeless|legacy|both]", file=sys.stderr)
        print("\n示例:", file=sys.stderr)
        print('  python3 voice_task_parser_typeless.py "要求马跃在4月30日前完成系统开发。"', file=sys.stderr)
        print('  python3 voice_task_parser_typeless.py "李明负责推进项目，第一阶段5月1日完成。" --mode both', file=sys.stderr)
        sys.exit(1)
    
    text = sys.argv[1]
    mode = "typeless"
    
    if "--mode" in sys.argv:
        mode_index = sys.argv.index("--mode")
        if mode_index + 1 < len(sys.argv):
            mode = sys.argv[mode_index + 1]
    
    result = parse_voice_task(text, mode=mode)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
