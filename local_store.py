#!/usr/bin/env python3
"""
NebulaFocus — Pure Local JSON Data Store & Gravity Scoring Engine (`local_store.py`).

Zero cloud dependencies, zero API keys, zero telemetry.
All projects and clusters are stored locally in `projects.json` (UTF-8).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PROJECTS_PATH = BASE_DIR / "projects.json"
DEFAULT_TEMPLATE_PATH = BASE_DIR / "ui_template.html"
DEFAULT_HUD_HTML_PATH = BASE_DIR / "nebula_focus.html"  # shipped sample build; never overwritten at runtime
# Runtime build with the user's own data. Git-ignored so personal tasks can never be committed by accident.
DEFAULT_LOCAL_HUD_HTML_PATH = BASE_DIR / "nebula_focus.local.html"

SNAPSHOT_PLACEHOLDER = "/*__ATTN_SNAPSHOT_PLACEHOLDER__*/null"

TIER_SCORES: dict[str, float] = {
    "P0": 100.0,
    "P1": 78.0,
    "P2": 52.0,
    "P3": 20.0,
}

DEFAULT_WEIGHTS: dict[str, float] = {
    "blocker": 45.0,
    "schedule": 30.0,
    "size": 25.0,
}

SLICE_MINUTES: dict[str, int] = {
    "2H": 120,
    "4H": 240,
    "6H": 360,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_sample_data() -> dict[str, Any]:
    """Return the built-in 5-cluster / 15-item sample dataset (100% synthetic, zero private data)."""
    now = utc_now_iso()
    clusters = [
        {
            "id": "game",
            "name": "独立游戏星团",
            "en_name": "INDIE GAME NEBULA",
            "color": "#f4b860",
            "accent": "#ffd996",
            "orbit_angle_deg": 18.0,
            "orbit_radius": 255.0,
            "orbit_y": 24.0,
            "description": "独立游戏原型、像素美术与关卡打磨",
        },
        {
            "id": "ai",
            "name": "AI效率工具",
            "en_name": "AI WORKFLOW CORE",
            "color": "#5ec8e5",
            "accent": "#a6ecff",
            "orbit_angle_deg": 90.0,
            "orbit_radius": 242.0,
            "orbit_y": -20.0,
            "description": "桌面小组件、本地工作流与轻量工具",
        },
        {
            "id": "media",
            "name": "内容与创作",
            "en_name": "CONTENT & VISUAL LAB",
            "color": "#a78bfa",
            "accent": "#ddd0ff",
            "orbit_angle_deg": 162.0,
            "orbit_radius": 262.0,
            "orbit_y": 26.0,
            "description": "技术美学分享、视觉实验与播客",
        },
        {
            "id": "life",
            "name": "成长与生活",
            "en_name": "CRAFT & FOCUS",
            "color": "#67e8b5",
            "accent": "#b7ffe3",
            "orbit_angle_deg": 234.0,
            "orbit_radius": 248.0,
            "orbit_y": -18.0,
            "description": "阅读卡片、运动计划与日常手感",
        },
        {
            "id": "ideas",
            "name": "灵感孵化池",
            "en_name": "IDEA INCUBATOR",
            "color": "#e8886f",
            "accent": "#ffc1ae",
            "orbit_angle_deg": 306.0,
            "orbit_radius": 260.0,
            "orbit_y": 18.0,
            "description": "随时冒出来的好玩小点子与原型验证",
        },
    ]

    def _item(
        pid: str,
        name: str,
        cid: str,
        tier: str,
        blocker: int,
        recency: int,
        size: int,
        stage: str,
        topic: str,
        reason: str,
        tag: str,
        is_active: bool = True,
    ) -> dict[str, Any]:
        return {
            "id": pid,
            "name": name,
            "cluster_id": cid,
            "schedule_tier": tier,
            "blocker_score": blocker,
            "recency_heat": recency,
            "size_score": size,
            "stage": stage,
            "topic": topic,
            "blocker_reason": reason,
            "tag": tag,
            "note": "",
            "is_active": is_active,
            "updated_at_utc": now,
        }

    projects = [
        _item("item-01", "像素咖啡馆模拟 · Pixel Cafe", "game", "P0", 78, 94, 88, "核心联调中", "昼夜光影与客人点单对话系统联调", "2 个动画状态机边界待收口", "Godot / GDScript", True),
        _item("item-02", "水墨山海解谜 Demo", "game", "P1", 54, 82, 74, "关卡打磨", "第三章机关谜题与水墨粒子过渡", "试玩版节奏微调", "Unity / C#", True),
        _item("item-03", "赛博猫猫桌面伴侣", "game", "P2", 28, 66, 48, "周末实验", "摸头反馈动画与极简像素贴图", "无明显阻塞，按兴趣推进", "TypeScript", True),
        _item("item-04", "3D星域桌面注意力挂件", "ai", "P0", 72, 98, 84, "手感打磨中", "桌面半透明悬浮窗与星轨引力权重", "整理开源发布包与文档", "Python / WebGL", True),
        _item("item-05", "本地离线语音速记盒", "ai", "P1", 46, 78, 66, "原型验证", "热键录音转文字并自动打标签入库", "中文标点分段准确率优化", "Python", True),
        _item("item-06", "自动卡点字幕小助手", "ai", "P2", 24, 62, 52, "稳定自用", "双语字幕样式模板与一键导出", "日常自用已跑通", "Python", True),
        _item("item-07", "技术美学视觉合集", "media", "P0", 64, 92, 70, "脚本定稿", "桌面星云挂件 15 秒实拍展示与配乐", "封面构图与首帧吸睛度打磨", "Markdown", True),
        _item("item-08", "独立开发周记播客", "media", "P1", 38, 74, 58, "待剪辑", "第 12 期：一人做小产品的踩坑复盘", "人声降噪与章节时间轴", "Audio", True),
        _item("item-09", "WebGL 流体星云着色器", "media", "P2", 32, 68, 62, "视觉实验", "域扭曲噪声与金色星核丁达尔光束", "帧率优化至 60fps 稳态", "GLSL", True),
        _item("item-10", "深度阅读与思维卡片", "life", "P1", 34, 80, 50, "每日习惯", "拆解《设计心理学》并沉淀卡片", "本周剩余 2 章读书笔记", "Obsidian", True),
        _item("item-11", "半程马拉松耐力计划", "life", "P2", 22, 72, 44, "规律训练", "本周 10km 节奏跑 + 力量恢复", "注意控制心率区间", "Health", True),
        _item("item-12", "手冲咖啡风味档案", "life", "P3", 10, 35, 28, "慢速归档", "耶加雪菲水温与研磨度记录", "纯生活兴趣归档", "Notes", False),
        _item("item-13", "极简磨砂番茄钟组件", "ideas", "P1", 48, 76, 56, "灵感验证", "极简玻璃拟态倒计时与白噪音", "交互动效小样验证中", "HTML / CSS", True),
        _item("item-14", "矿物配色自动提取器", "ideas", "P2", 20, 58, 42, "想法记录", "从古画中自动抽取 5 色卡与 CSS 变量", "待排期试做小样", "Python", True),
        _item("item-15", "深空暗黑主题变量包", "ideas", "P3", 12, 30, 36, "已沉淀", "统一字体、边框微光与毛玻璃规范", "已打包归档备用", "CSS", False),
    ]

    return {
        "schema_version": "1.0.0",
        "updated_at_utc": now,
        "clusters": clusters,
        "projects": projects,
    }


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _clamp(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def _slugify_id(name: str, existing_ids: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24]
    base = slug or "item"
    candidate = base
    idx = 2
    while candidate in existing_ids:
        candidate = f"{base}-{idx}"
        idx += 1
    return candidate


def load_raw_data(path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    """Load `projects.json`, auto-creating with sample data if missing."""
    if not path.is_file():
        sample = default_sample_data()
        _atomic_write_json(path, sample)
        return sample
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("projects"), list):
        raise ValueError(f"Invalid projects.json structure in {path}")
    if not isinstance(raw.get("clusters"), list) or not raw["clusters"]:
        raw["clusters"] = default_sample_data()["clusters"]
    return raw


def save_raw_data(data: dict[str, Any], path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    data["updated_at_utc"] = utc_now_iso()
    _atomic_write_json(path, data)
    return data


def build_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    """Compute attention scores, time-slice allocations, and rankings from raw local JSON."""
    clusters = raw.get("clusters") or default_sample_data()["clusters"]
    cluster_map = {c["id"]: c for c in clusters if isinstance(c, dict) and c.get("id")}
    default_cluster = clusters[0]

    wb = DEFAULT_WEIGHTS["blocker"]
    ws = DEFAULT_WEIGHTS["schedule"]
    wz = DEFAULT_WEIGHTS["size"]
    w_sum = wb + ws + wz

    normalized: list[dict[str, Any]] = []
    for item in raw.get("projects", []):
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        name = str(item.get("name") or pid or "未命名星体").strip()
        if not pid:
            continue
        cid = str(item.get("cluster_id") or default_cluster["id"]).strip()
        cluster = cluster_map.get(cid, default_cluster)

        tier = str(item.get("schedule_tier") or "P2").upper()
        if tier not in TIER_SCORES:
            tier = "P2"

        blocker = _clamp(item.get("blocker_score"), 0.0, 100.0, 30.0)
        recency = _clamp(item.get("recency_heat"), 0.0, 100.0, 75.0)
        size = _clamp(item.get("size_score"), 0.0, 100.0, 50.0)
        schedule_score = round(0.65 * TIER_SCORES[tier] + 0.35 * recency, 1)
        attention_score = round((wb * blocker + ws * schedule_score + wz * size) / w_sum, 1)
        is_active = bool(item.get("is_active", True))

        normalized.append(
            {
                "id": pid,
                "name": name,
                "cluster_id": cluster["id"],
                "cluster_name": cluster["name"],
                "cluster_color": cluster["color"],
                "is_active": is_active,
                "is_archived": not is_active,
                "stage": str(item.get("stage") or "进行中").strip(),
                "topic": str(item.get("topic") or "").strip(),
                "blocker_reason": str(item.get("blocker_reason") or "").strip(),
                "tag": str(item.get("tag") or "").strip(),
                "note": str(item.get("note") or "").strip(),
                "blocker_score": round(blocker, 1),
                "heuristic_blocker_score": round(blocker, 1),
                "schedule_tier": tier,
                "recency_heat": round(recency, 1),
                "schedule_score": schedule_score,
                "size_score": round(size, 1),
                "attention_score": attention_score,
                "updated_at_utc": str(item.get("updated_at_utc") or raw.get("updated_at_utc") or utc_now_iso()),
                "allocated_minutes": {"2H": 0, "4H": 0, "6H": 0},
                "share_pct": 0.0,
                "rank": 0,
            }
        )

    normalized.sort(key=lambda x: (-x["attention_score"], -x["blocker_score"], x["name"]))
    active_items = [p for p in normalized if p["is_active"]]
    active_sum = sum(max(1.0, p["attention_score"]) for p in active_items) or 1.0

    for idx, p in enumerate(normalized, start=1):
        p["rank"] = idx
        if p["is_active"]:
            share = max(1.0, p["attention_score"]) / active_sum
            p["share_pct"] = round(share * 100.0, 1)
            for label, total_mins in SLICE_MINUTES.items():
                p["allocated_minutes"][label] = int(round(share * total_mins))

    return {
        "schema_version": "1.0.0",
        "theme": "NEBULA-FOCUS-LOCAL",
        "generated_at_utc": utc_now_iso(),
        "meta": {
            "total_projects": len(normalized),
            "active_projects": len(active_items),
            "archived_projects": len(normalized) - len(active_items),
            "cluster_count": len(clusters),
            "storage_mode": "local_json",
        },
        "clusters": clusters,
        "projects": normalized,
        "overrides": {},
    }


def load_snapshot(path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    return build_snapshot(load_raw_data(path))


def upsert_project(payload: dict[str, Any], path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    """Create a new project or update an existing one in `projects.json`."""
    raw = load_raw_data(path)
    projects: list[dict[str, Any]] = raw["projects"]
    existing_ids = {str(p.get("id") or "") for p in projects}

    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("Missing required field: 'name'")

    req_id = str(payload.get("id") or "").strip()
    target = next((p for p in projects if p.get("id") == req_id), None) if req_id else None

    tier = str(payload.get("schedule_tier") or (target.get("schedule_tier") if target else "P1")).upper()
    if tier not in TIER_SCORES:
        tier = "P1"

    entry = {
        "id": target["id"] if target else (req_id if req_id and req_id not in existing_ids else _slugify_id(name, existing_ids)),
        "name": name,
        "cluster_id": str(payload.get("cluster_id") or (target.get("cluster_id") if target else raw["clusters"][0]["id"])).strip(),
        "schedule_tier": tier,
        "blocker_score": round(_clamp(payload.get("blocker_score"), 0.0, 100.0, float(target.get("blocker_score", 40.0)) if target else 40.0), 1),
        "recency_heat": round(_clamp(payload.get("recency_heat"), 0.0, 100.0, float(target.get("recency_heat", 85.0)) if target else 85.0), 1),
        "size_score": round(_clamp(payload.get("size_score"), 0.0, 100.0, float(target.get("size_score", 55.0)) if target else 55.0), 1),
        "stage": str(payload.get("stage") if payload.get("stage") is not None else (target.get("stage", "进行中") if target else "进行中")).strip(),
        "topic": str(payload.get("topic") if payload.get("topic") is not None else (target.get("topic", "") if target else "")).strip(),
        "blocker_reason": str(payload.get("blocker_reason") if payload.get("blocker_reason") is not None else (target.get("blocker_reason", "") if target else "")).strip(),
        "tag": str(payload.get("tag") if payload.get("tag") is not None else (target.get("tag", "") if target else "")).strip(),
        "note": str(payload.get("note") if payload.get("note") is not None else (target.get("note", "") if target else "")).strip(),
        "is_active": bool(payload.get("is_active", target.get("is_active", True) if target else True)),
        "updated_at_utc": utc_now_iso(),
    }

    if target is not None:
        idx = projects.index(target)
        projects[idx] = entry
    else:
        projects.append(entry)

    save_raw_data(raw, path)
    return build_snapshot(raw)


def delete_project(project_id: str, path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    pid = str(project_id or "").strip()
    if not pid:
        raise ValueError("Missing required field: 'id'")
    raw = load_raw_data(path)
    before = len(raw["projects"])
    raw["projects"] = [p for p in raw["projects"] if p.get("id") != pid]
    if len(raw["projects"]) == before:
        raise ValueError(f"Project not found: {pid}")
    save_raw_data(raw, path)
    return build_snapshot(raw)


def apply_override(payload: dict[str, Any], path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    """Quick update of schedule_tier, blocker_score, and note on an existing project."""
    pid = str(payload.get("project") or payload.get("id") or "").strip()
    if not pid:
        raise ValueError("Missing required field: 'project'")
    raw = load_raw_data(path)
    target = next((p for p in raw["projects"] if p.get("id") == pid), None)
    if target is None:
        raise ValueError(f"Project not found: {pid}")

    tier = payload.get("schedule_tier")
    if tier and str(tier).upper() in TIER_SCORES:
        target["schedule_tier"] = str(tier).upper()

    blocker_ovr = payload.get("blocker_override")
    if blocker_ovr is not None:
        target["blocker_score"] = round(_clamp(blocker_ovr, 0.0, 100.0, float(target.get("blocker_score", 30.0))), 1)

    if payload.get("note") is not None:
        target["note"] = str(payload.get("note")).strip()

    if payload.get("is_active") is not None:
        target["is_active"] = bool(payload.get("is_active"))

    target["updated_at_utc"] = utc_now_iso()
    save_raw_data(raw, path)
    return build_snapshot(raw)


def import_data(payload: dict[str, Any], path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("projects"), list):
        raise ValueError("Import JSON must contain a 'projects' array")
    clusters = payload.get("clusters")
    if not isinstance(clusters, list) or not clusters:
        clusters = default_sample_data()["clusters"]
    cleaned = {
        "schema_version": "1.0.0",
        "updated_at_utc": utc_now_iso(),
        "clusters": clusters,
        "projects": payload["projects"],
    }
    save_raw_data(cleaned, path)
    return build_snapshot(cleaned)


def reset_sample_data(path: Path = DEFAULT_PROJECTS_PATH) -> dict[str, Any]:
    sample = default_sample_data()
    save_raw_data(sample, path)
    return build_snapshot(sample)


def render_standalone_html(
    snapshot: dict[str, Any],
    template_path: Path = DEFAULT_TEMPLATE_PATH,
    output_path: Path | None = DEFAULT_HUD_HTML_PATH,
) -> str:
    template = template_path.read_text(encoding="utf-8")
    if SNAPSHOT_PLACEHOLDER not in template:
        raise ValueError(f"Placeholder {SNAPSHOT_PLACEHOLDER!r} not found in {template_path}")
    payload_js = json.dumps(snapshot, ensure_ascii=False).replace("</script>", "<\\/script>")
    rendered = template.replace(SNAPSHOT_PLACEHOLDER, payload_js, 1)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(".html.tmp")
        tmp.write_text(rendered, encoding="utf-8")
        os.replace(tmp, output_path)
    return rendered
