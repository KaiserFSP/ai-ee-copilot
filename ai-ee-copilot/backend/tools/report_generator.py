"""
Report generation tools — Markdown to PDF/Word/HTML export.
"""
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional


def generate_html_report(
    title: str,
    executive_summary: str,
    sections: List[Dict[str, Any]],
    action_items: List[Dict[str, Any]],
    project_name: str = "",
) -> str:
    """Generate a styled HTML report."""
    sections_html = ""
    for section in sections:
        sections_html += f"""
        <div class="section {'has-issues' if section.get('hasIssues') else ''}">
            <h2>{section.get('title', '')}</h2>
            <div class="section-content">{section.get('content', '')}</div>
        </div>
        """

    action_html = ""
    for item in action_items:
        priority_class = f"priority-{item.get('priority', 'P3').lower()}"
        action_html += f"""
        <tr class="{priority_class}">
            <td><span class="badge badge-{priority_class}">{item.get('priority', '')}</span></td>
            <td>{item.get('description', '')}</td>
            <td>{item.get('category', '')}</td>
            <td>{item.get('status', 'pending')}</td>
        </tr>
        """

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <title>{title}</title>
    <style>
        :root {{
            --primary: #2563eb;
            --danger: #dc2626;
            --warning: #d97706;
            --success: #16a34a;
            --border: #e5e7eb;
            --bg: #ffffff;
            --text: #1f2937;
            --muted: #6b7280;
        }}
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
            color: var(--text);
            line-height: 1.6;
            padding: 40px 60px;
            max-width: 900px;
            margin: 0 auto;
        }}
        .cover {{
            text-align: center;
            padding: 60px 0;
            border-bottom: 3px solid var(--primary);
            margin-bottom: 30px;
        }}
        .cover h1 {{ font-size: 28px; color: var(--primary); margin-bottom: 8px; }}
        .cover .meta {{ color: var(--muted); font-size: 14px; }}
        .summary {{
            background: #f0f9ff;
            border-left: 4px solid var(--primary);
            padding: 16px 20px;
            margin-bottom: 24px;
            border-radius: 4px;
        }}
        .section {{
            margin-bottom: 24px;
            padding-bottom: 16px;
            border-bottom: 1px solid var(--border);
        }}
        .section h2 {{
            font-size: 18px;
            margin-bottom: 8px;
            color: var(--primary);
        }}
        .section-content {{
            font-size: 14px;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 16px 0;
            font-size: 13px;
        }}
        th, td {{
            border: 1px solid var(--border);
            padding: 8px 12px;
            text-align: left;
        }}
        th {{ background: #f9fafb; font-weight: 600; }}
        .badge {{
            display: inline-block;
            padding: 2px 8px;
            border-radius: 12px;
            font-size: 11px;
            font-weight: 600;
        }}
        .badge-priority-p0 {{ background: #fef2f2; color: var(--danger); }}
        .badge-priority-p1 {{ background: #fffbeb; color: var(--warning); }}
        .badge-priority-p2 {{ background: #f3f4f6; color: var(--muted); }}
        .footer {{
            margin-top: 40px;
            padding-top: 16px;
            border-top: 1px solid var(--border);
            text-align: center;
            color: var(--muted);
            font-size: 12px;
        }}
        @media print {{
            body {{ padding: 20px; }}
            .section {{ break-inside: avoid; }}
        }}
    </style>
</head>
<body>
    <div class="cover">
        <h1>{title}</h1>
        <div class="meta">
            <p>项目: {project_name or '未指定'}</p>
            <p>生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
            <p>生成工具: AI电子工程师副驾驶</p>
        </div>
    </div>

    <div class="summary">
        <h2 style="font-size:16px; margin-bottom:8px;">📊 执行摘要</h2>
        <div>{executive_summary}</div>
    </div>

    {sections_html}

    <h2>📋 行动清单</h2>
    <table>
        <thead>
            <tr><th>优先级</th><th>描述</th><th>类别</th><th>状态</th></tr>
        </thead>
        <tbody>{action_html}</tbody>
    </table>

    <div class="footer">
        <p>此报告由AI电子工程师副驾驶自动生成，供工程师参考。所有建议需经人工审核确认。</p>
    </div>
</body>
</html>"""

    return html


def generate_markdown_report(
    title: str,
    executive_summary: str,
    sections: List[Dict[str, Any]],
    action_items: List[Dict[str, Any]],
    project_name: str = "",
) -> str:
    """Generate a Markdown report."""
    lines = [
        f"# {title}",
        "",
        f"> 项目: {project_name or '未指定'} | 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "---",
        "",
        "## 📊 执行摘要",
        "",
        executive_summary,
        "",
        "---",
        "",
    ]

    for section in sections:
        lines.append(f"## {section.get('title', '')}")
        lines.append("")
        lines.append(section.get('content', ''))
        lines.append("")
        lines.append("---")
        lines.append("")

    lines.append("## 📋 行动清单")
    lines.append("")
    lines.append("| 优先级 | 描述 | 类别 | 状态 |")
    lines.append("|--------|------|------|------|")

    for item in action_items:
        priority = item.get('priority', '')
        desc = item.get('description', '')
        cat = item.get('category', '')
        status_map = {'pending': '待处理', 'in_progress': '进行中', 'done': '已完成'}
        status = status_map.get(item.get('status', 'pending'), '待处理')
        lines.append(f"| {priority} | {desc} | {cat} | {status} |")

    lines.append("")
    lines.append("---")
    lines.append("*此报告由AI电子工程师副驾驶自动生成*")

    return "\n".join(lines)


def save_report(
    content: str,
    format: str = "html",
    output_dir: Optional[str] = None,
) -> str:
    """Save a report to disk and return the file path."""
    from config import config

    if output_dir is None:
        output_dir = config.data_dir / "exports"

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"report_{timestamp}.{format}" if format != "word" else f"report_{timestamp}.docx"
    filepath = output_path / filename

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

    return str(filepath)


def generate_word_report(
    title: str,
    executive_summary: str,
    sections: List[Dict[str, Any]],
    action_items: List[Dict[str, Any]],
    project_name: str = "",
) -> Optional[str]:
    """
    Generate a Word (.docx) report.
    Requires python-docx package.
    """
    try:
        from docx import Document
        from docx.shared import Inches, Pt, Cm, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.enum.table import WD_TABLE_ALIGNMENT
    except ImportError:
        return None  # python-docx not installed

    doc = Document()

    # Page setup
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)

    # Title
    title_para = doc.add_heading(title, level=0)
    title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Meta
    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta.add_run(f"项目: {project_name or '未指定'} | {datetime.now().strftime('%Y-%m-%d %H:%M')}").font.size = Pt(10)

    doc.add_paragraph()

    # Executive Summary
    doc.add_heading('📊 执行摘要', level=2)
    doc.add_paragraph(executive_summary)

    # Sections
    for s in sections:
        doc.add_heading(s.get('title', ''), level=2)
        doc.add_paragraph(s.get('content', ''))

    # Action Items
    doc.add_heading('📋 行动清单', level=2)
    if action_items:
        table = doc.add_table(rows=1, cols=4)
        table.style = 'Light Grid Accent 1'
        table.alignment = WD_TABLE_ALIGNMENT.CENTER

        # Header
        headers = table.rows[0].cells
        for i, text in enumerate(['优先级', '描述', '类别', '状态']):
            headers[i].text = text

        # Rows
        for item in action_items:
            row = table.add_row().cells
            status_map = {'pending': '待处理', 'in_progress': '进行中', 'done': '已完成'}
            row[0].text = item.get('priority', '')
            row[1].text = item.get('description', '')
            row[2].text = item.get('category', '')
            row[3].text = status_map.get(item.get('status', 'pending'), '待处理')

    # Footer
    doc.add_paragraph()
    footer = doc.add_paragraph('此报告由AI电子工程师副驾驶自动生成')
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Save
    from config import config
    output_path = config.data_dir / "exports"
    output_path.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = output_path / f"report_{timestamp}.docx"

    doc.save(str(filepath))
    return str(filepath)
