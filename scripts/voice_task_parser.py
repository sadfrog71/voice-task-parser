#!/usr/bin/env python3
"""
Voice Task Parser — 语音任务识别与拆解

将领导发布的语音转文字内容，自动解析为结构化任务清单。

使用方式:
    python3 voice_task_parser.py "语音转文字内容"
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

# 人员数据库路径
DB_PATH = Path.home() / ".openclaw/skills/voice-task-parser/supervisor_db.json"

# 人员抽取正则模式
PERSON_PATTERNS = [
    r"要求\s*(\S{2,4})",
    r"(\S{2,4})\s*负责",
    r"(\S{2,4})\s*在",
    r"由\s*(\S{2,4})\s*完成",
    r"(\S{2,4})\s*提交",
    r"(\S{2,4})\s*牵头",
    r"(\S{2,4})\s*主导",
]

# 督办节点拆分正则模式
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


def load_db() -> dict:
    """加载人员数据库，如果不存在则创建示例数据。"""
    if not DB_PATH.exists():
        sample = {
            "人员清单": [
                {"姓名": "马跃", "部门": "平行数字科技", "角色": ["归属人", "督办人"]},
                {"姓名": "李明", "部门": "技术部", "角色": ["归属人"]},
                {"姓名": "王芳", "部门": "产品部", "角色": ["归属人", "督办人"]},
                {"姓名": "张强", "部门": "运营部", "角色": ["归属人"]},
            ]
        }
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        DB_PATH.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已创建示例人员数据库: {DB_PATH}", file=sys.stderr)
        return sample
    return json.loads(DB_PATH.read_text(encoding="utf-8"))


def match_person(name: str, db: dict, role: str) -> str | None:
    """
    从数据库中匹配人员。
    role: '归属人' 或 '督办人'
    策略：精确匹配 → 模糊包含匹配 → None（留空）
    """
    candidates = [p for p in db["人员清单"] if role in p.get("角色", [])]
    name = name.strip()
    
    # 精确匹配
    for p in candidates:
        if p["姓名"] == name:
            return p["姓名"]
    
    # 模糊包含匹配
    for p in candidates:
        if name in p["姓名"] or p["姓名"] in name:
            return p["姓名"]
    
    return None


def parse_deadline(text: str) -> str | None:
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


def parse_recurrence(text: str) -> str:
    """
    解析重复设置。注意排除日期中的'月'字干扰。
    例如 "4月30日" 中的"月"不应触发"每月"判断。
    """
    if "一次" in text or "一次性" in text:
        return "一次性任务"
    if "每天" in text:
        return "每天"
    if "每周" in text or ("周" in text and re.search(r"\d+月", text) is None):
        return "每周"
    # 排除日期中的"月"（如"4月30日"）
    if "每月" in text or (re.search(r"\d+月\d+日", text) is None and "月" in text and "日" not in text):
        return "每月"
    if "循环" in text or "重复" in text or "定期" in text:
        return "周期性任务"
    
    return "一次性任务"


def classify_task(text: str) -> str:
    """
    判断任务类型。
    策略：明确信号优先（一次性 → 督办关键词 → 常规关键词 → 默认日常）
    注意：项目名含"督办XX系统"不触发督办任务判定。
    """
    # 明确信号：出现"一次性"（且无阶段/节点标记）→ 日常循环任务
    if "一次" in text and "阶段" not in text and "节点" not in text:
        return "日常循环任务"
    
    # 督办任务关键词（排除项目名）
    project_suffix = ("系统", "平台", "模块", "软件", "产品", "工具")
    supervise_kw_real = [
        "跟进", "监控", "追踪", "阶段性", "分解", "拆解",
        "第一阶段", "第二阶段", "第三阶段",
        "第一步", "第二步", "第三步",
        "节点一", "节点二", "节点三",
    ]
    
    for kw in supervise_kw_real:
        if kw in text:
            return "督办任务"
    
    # "督办" 作为独立词（非项目名）
    for m in re.finditer(r"督办(?!" + "|".join(project_suffix) + r")", text):
        return "督办任务"
    
    # 常规循环任务关键词
    routine_kw = ["循环", "每日", "每周", "每月", "定期", "常规"]
    for kw in routine_kw:
        if kw in text:
            return "日常循环任务"
    
    return "日常循环任务"


def extract_person(text: str, db: dict) -> tuple[str | None, str | None]:
    """抽取归属人和督办人。"""
    assignee, supervisor = None, None
    
    for pattern in PERSON_PATTERNS:
        m = re.search(pattern, text)
        if m:
            raw = m.group(1)
            assignee = match_person(raw, db, "归属人")
            if not assignee:
                supervisor = match_person(raw, db, "督办人")
            if assignee or supervisor:
                break
    
    return assignee, supervisor


def extract_theme(text: str) -> str:
    """抽取任务主题，优先取动作词后的名词短语。"""
    patterns = [
        r"完成[的之]?(.+?)[，,。]",
        r"开发[的之]?(.+?)[，,。]",
        r"推进[的之]?(.+?)[，,。]",
        r"做好?(.+?)[，,。]",
        r"落实[的之]?(.+?)[，,。]",
    ]
    
    for p in patterns:
        m = re.search(p, text)
        if m:
            theme = m.group(1).strip()
            if len(theme) > 5:
                return theme
    
    return text.strip()[:30]


def split_nodes(text: str, db: dict) -> list:
    """
    拆分督办任务为多节点。
    日期解析策略：从节点标记词位置向后截取文本片段，在该片段中解析该节点对应的日期。
    """
    nodes = []
    seen = set()
    
    for pattern, _ in NODE_PATTERNS:
        for m in re.finditer(pattern, text):
            label = m.group(1).strip()
            label = re.sub(r"[。，,；；]$", "", label)
            
            if label and label not in seen and len(label) > 2:
                seen.add(label)
                
                # 从节点标记位置开始截取，在片段中解析该节点的截止时间
                segment = text[m.start():]
                node_date = None
                dm = re.search(r"\d{1,2}月\d{1,2}日", segment)
                
                if dm:
                    try:
                        month = int(dm.group()[:dm.group().find("月")])
                        day = int(dm.group()[dm.group().find("月")+1:dm.group().find("日")])
                        node_date = f"{datetime.now().year}-{month:02d}-{day:02d}"
                    except:
                        pass
                
                nodes.append({
                    "节点名称": label,
                    "督办人": None,
                    "督办时间": node_date,
                    "归属人": None
                })
    
    return nodes


def parse_voice_task(text: str) -> dict:
    """主解析函数。"""
    db = load_db()
    task_type = classify_task(text)
    assignee, supervisor = extract_person(text, db)
    deadline = parse_deadline(text)
    recurrence = parse_recurrence(text)
    theme = extract_theme(text)
    
    if task_type == "日常循环任务":
        return {
            "任务类型": "日常循环任务",
            "任务主题": theme,
            "任务归属人": assignee,
            "截止时间": deadline,
            "重复设置": recurrence,
            "任务描述": text.strip()
        }
    else:
        nodes = split_nodes(text, db)
        
        if not nodes:
            nodes = [{
                "节点名称": text.strip()[:80],
                "督办人": supervisor,
                "督办时间": deadline,
                "归属人": assignee
            }]
        else:
            for node in nodes:
                node["督办人"] = supervisor
                node["归属人"] = assignee
        
        return {
            "任务类型": "督办任务",
            "督办主题": theme,
            "督办说明": text.strip(),
            "任务标签": [],
            "节点任务": nodes
        }


def main():
    """主入口。"""
    if len(sys.argv) < 2:
        print("用法: python3 voice_task_parser.py '语音转文字内容'", file=sys.stderr)
        print("\n示例:", file=sys.stderr)
        print('  python3 voice_task_parser.py "要求平行数字科技 马跃。在4月30日前完成事务督办系统的开发，并试用测试。一次性任务。"', file=sys.stderr)
        sys.exit(1)
    
    text = sys.argv[1]
    result = parse_voice_task(text)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
