from __future__ import annotations

import json as _json
from pathlib import Path


def sync_chapter_markdown(workspace_dir: str, data_dir: str) -> int:
    root = Path(workspace_dir)
    json_dir = root / data_dir / "chapters"
    md_dir = root / "chapters"

    if not json_dir.exists():
        return 0

    latest_by_number: dict[int, Path] = {}
    for jf in json_dir.glob("*.json"):
        try:
            data = _json.loads(jf.read_text(encoding="utf-8"))
            cn = data.get("chapter_number", 0)
            if cn <= 0:
                continue
            mtime = jf.stat().st_mtime
            existing = latest_by_number.get(cn)
            if existing is None or mtime > existing.stat().st_mtime:
                latest_by_number[cn] = jf
        except Exception:
            continue

    count = 0
    for cn, jf in sorted(latest_by_number.items()):
        data = _json.loads(jf.read_text(encoding="utf-8"))
        md_path = md_dir / f"chapter_{cn}.md"

        content = data.get("content", "")
        title = data.get("title", "\u672a\u547d\u540d")
        status = data.get("status", "draft")
        word_count = data.get("word_count", len(content))
        arc_id = data.get("arc_id", "")
        plot_points = data.get("plot_points", [])

        md = f"# {title}\n\n"
        md += f"**\u7ae0\u8282\u53f7\uff1a** {cn}\n**\u72b6\u6001\uff1a** {status}\n**\u5b57\u6570\uff1a** {word_count}\n"
        if arc_id:
            md += f"**\u6240\u5c5e\u5f27\uff1a** {arc_id}\n"
        if plot_points:
            md += "**\u5173\u952e\u60c5\u8282\uff1a**\n"
            for p in plot_points:
                md += f"- {p}\n"
        md += f"\n---\n\n{content}\n"

        md_dir.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
        count += 1

    return count


def summarize_novel(workspace_dir: str, data_dir: str = "novel_data") -> str:
    root = Path(workspace_dir)
    lines = []

    meta_path = root / data_dir / "novel_meta.json"
    if meta_path.exists():
        try:
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            nt = meta.get("novel_title", "\u672a\u547d\u540d\u4f5c\u54c1")
            lines.append(f"  \u4e66\u540d: {nt}")
        except Exception:
            pass

    outline_path = root / data_dir / "outline.json"
    total_planned = 0
    if outline_path.exists():
        try:
            o = _json.loads(outline_path.read_text(encoding="utf-8"))
            genre = o.get("genre", "\u672a\u77e5")
            lines.append(f"  \u7c7b\u578b: {genre}")
            acts = o.get("acts", [])
            total_planned = o.get("total_chapters", 0) or sum(a.get("chapters_planned", 0) for a in acts)
        except Exception:
            pass

    ch_dir = root / data_dir / "chapters"
    latest_chapters: dict[int, tuple[int, str, int, str]] = {}
    if ch_dir.exists():
        for jf in sorted(ch_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                d = _json.loads(jf.read_text(encoding="utf-8"))
                cn = d.get("chapter_number", 0)
                if cn <= 0:
                    continue
                title = d.get("title", "\u65e0\u6807\u9898")
                wc = d.get("word_count", 0)
                status = d.get("status", "draft")
                if cn not in latest_chapters:
                    latest_chapters[cn] = (cn, title, wc, status)
            except Exception:
                continue

    actual_written = len(latest_chapters)
    lines.append(f"  \u5927\u7eb2: {actual_written}/{total_planned} \u7ae0\u5df2\u5b8c\u6210")

    if latest_chapters:
        chapters_found = sorted(latest_chapters.values())
        lines.append(f"  \u7ae0\u8282 ({len(chapters_found)} \u7ae0):")
        for cn, title, wc, status in chapters_found:
            status_icon = {"draft": "\u25cb", "revised": "\u25d0", "final": "\u25cf"}.get(status, "\u25cb")
            lines.append(f"    {status_icon} \u7b2c{cn}\u7ae0 {title} ({wc}\u5b57)")

    chars_dir = root / data_dir / "characters"
    chars_found = []
    seen_names: set[str] = set()
    if chars_dir.exists():
        for jf in sorted(chars_dir.glob("character_*.json")):
            try:
                d = _json.loads(jf.read_text(encoding="utf-8"))
                name = d.get("name", "\u672a\u77e5")
                if name not in seen_names:
                    seen_names.add(name)
                    role = d.get("role", "unknown")
                    chars_found.append((name, role))
            except Exception:
                pass

    if chars_found:
        lines.append(f"  \u4eba\u7269 ({len(chars_found)}):")
        for name, role in chars_found:
            role_icon = {"protagonist": "\u2605", "supporting": "\u2606", "antagonist": "\u2717", "minor": "\u00b7"}.get(role, "\u25cb")
            lines.append(f"    {role_icon} {name} ({role})")

    ws_dir = root / data_dir / "world_settings"
    ws_found = []
    seen_ws: set[str] = set()
    if ws_dir.exists():
        for jf in sorted(ws_dir.glob("world_*.json")):
            try:
                d = _json.loads(jf.read_text(encoding="utf-8"))
                cat = d.get("category", "\u672a\u77e5")
                name = d.get("name", "\u672a\u77e5")
                key = f"{cat}/{name}"
                if key not in seen_ws:
                    seen_ws.add(key)
                    ws_found.append((cat, name))
            except Exception:
                pass

    if ws_found:
        lines.append(f"  \u4e16\u754c\u89c2 ({len(ws_found)} \u9879):")
        for cat, name in ws_found:
            lines.append(f"    \u00b7 [{cat}] {name}")

    return "\n".join(lines) if lines else "  (\u6682\u65e0\u6570\u636e)"


def summarize_quality(workspace_dir: str, data_dir: str = "novel_data") -> str:
    root = Path(workspace_dir)
    scores_dir = root / data_dir / "quality_scores"

    if not scores_dir.exists():
        return ""

    scores = []
    for sf in sorted(scores_dir.glob("*.json")):
        try:
            s = _json.loads(sf.read_text(encoding="utf-8"))
            scores.append(s)
        except Exception:
            continue

    if not scores:
        return ""

    valid = [s for s in scores if s.get("verdict") == "PASS"]
    avg = sum(s.get("total_score", 0) for s in valid) / len(valid) if valid else 0
    pass_rate = len(valid) / len(scores) * 100 if scores else 0

    lines = [f"  \u8d28\u91cf\u8bc4\u5206: \u5e73\u5747 {avg:.1f} \u5206, \u901a\u8fc7\u7387 {pass_rate:.0f}% ({len(valid)}/{len(scores)})"]

    top3 = sorted(valid, key=lambda x: x.get("total_score", 0), reverse=True)[:3]
    if top3:
        lines.append("  \u6700\u9ad8\u5206\u7ae0\u8282:")
        for s in top3:
            lines.append(f"    \u2605 \u7b2c{s.get('chapter_number', '?')}\u7ae0\u300a{s.get('title', '?')}\u300b: {s.get('total_score', 0)}\u5206")

    return "\n".join(lines)


def collect_output_files(workspace_dir: str) -> list[str]:
    root = Path(workspace_dir)
    if not root.exists():
        return []

    important_patterns = [
        "chapters/*.md",
        "*.md",
        "outline.md",
        "world_building.md",
        "plot_memory.md",
        "quality_memory.md",
        "logs/*.log",
        "logs/*.json",
        "novel_data/**/chapter_*.json",
        "novel_data/**/character_*.json",
        "novel_data/**/world_*.json",
        "novel_data/quality_scores/*.json",
        "novel_data/quality_memory.json",
        "novel_data/**/*.json",
    ]

    files_set: set[str] = set()
    for pattern in important_patterns:
        for p in sorted(root.glob(pattern)):
            rel = str(p.relative_to(root)).replace("\\", "/")
            files_set.add(rel)

    result = sorted(files_set)
    md_files = [f for f in result if f.endswith(".md")]
    other_files = [f for f in result if not f.endswith(".md")]
    return md_files + other_files