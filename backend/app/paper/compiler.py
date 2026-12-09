"""论文多格式编译导出（Word .docx / Typst .typ + PDF / LaTeX .tex）与自动质量验收。"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

IMAGE_MD_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
PLACEHOLDER_PATTERNS = [
    r"\bTODO\b",
    r"\bTBD\b",
    r"\bFIXME\b",
    r"待补充",
    r"此处插入",
    r"xxx\.png",
]


def export_docx(markdown_text: str, work_dir: Path, title: str = "数学建模论文") -> Path:
    """使用纯 Python (python-docx) 将 Markdown 论文转为结构清晰、内嵌图表的 Word 文档。"""
    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Songti SC"
    normal_style.font.size = Pt(11)

    lines = markdown_text.splitlines()
    in_code_block = False
    code_lines: list[str] = []
    table_buffer: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_buffer
        if not table_buffer:
            return
        # 过滤掉 Markdown 表头分隔行 |---|---|
        rows = [
            r
            for r in table_buffer
            if not all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in r if c.strip())
        ]
        if rows:
            col_count = max(len(r) for r in rows)
            table = doc.add_table(rows=len(rows), cols=col_count)
            table.style = "Table Grid"
            for r_idx, row in enumerate(rows):
                for c_idx in range(col_count):
                    val = row[c_idx].strip() if c_idx < len(row) else ""
                    table.cell(r_idx, c_idx).text = val
            doc.add_paragraph()
        table_buffer = []

    for raw_line in lines:
        line = raw_line.rstrip()

        if line.strip().startswith("```"):
            flush_table()
            if in_code_block:
                p = doc.add_paragraph()
                run = p.add_run("\n".join(code_lines))
                run.font.name = "Menlo"
                run.font.size = Pt(9)
                code_lines = []
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(line)
            continue

        if line.strip().startswith("|") and line.strip().endswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            table_buffer.append(cells)
            continue
        else:
            flush_table()

        stripped = line.strip()
        if not stripped:
            continue

        # 图片行 ![caption](path)
        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2).strip()
            img_path = (work_dir / rel_path).resolve()
            if img_path.exists() and img_path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.add_run().add_picture(str(img_path), width=Inches(5.6))
                if caption:
                    cap_p = doc.add_paragraph(caption)
                    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue

        if stripped.startswith("# "):
            h = doc.add_heading(stripped[2:].strip(), level=0)
            h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:].strip(), level=1)
        elif stripped.startswith("### "):
            doc.add_heading(stripped[4:].strip(), level=2)
        elif stripped.startswith("#### "):
            doc.add_heading(stripped[5:].strip(), level=3)
        elif stripped.startswith(("- ", "* ")):
            doc.add_paragraph(_clean_inline_md(stripped[2:].strip()), style="List Bullet")
        elif re.match(r"^\d+\.\s+", stripped):
            doc.add_paragraph(
                _clean_inline_md(re.sub(r"^\d+\.\s+", "", stripped)),
                style="List Number",
            )
        else:
            doc.add_paragraph(_clean_inline_md(stripped))

    flush_table()
    out_path = work_dir / "paper.docx"
    doc.save(str(out_path))
    return out_path


def _clean_inline_md(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    return text


def export_typst_and_pdf(
    markdown_text: str,
    work_dir: Path,
    *,
    title: str,
    language: str = "zh",
) -> tuple[Path, Path | None, str]:
    """生成自包含 Typst 源码；若本机已安装 typst CLI，则自动编译输出 paper.pdf。"""
    typ_lines: list[str] = [
        '#set page(paper: "a4", margin: (x: 2.5cm, y: 2.5cm), numbering: "1")',
        '#set text(font: ("Songti SC", "PingFang SC", "Noto Serif CJK SC", "SimSun", "Linux Libertine"), size: 11pt, lang: "'
        + ("en" if language == "en" else "zh")
        + '")',
        "#set par(leading: 0.8em, justify: true)",
        "#set heading(numbering: \"1.1\")",
        "",
        "#align(center)[",
        f'  #text(size: 18pt, weight: "bold")[{_escape_typst(title)}]',
        "]",
        "#v(1em)",
        "",
    ]

    in_code = False
    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            in_code = not in_code
            typ_lines.append("```" + (stripped[3:] if in_code else ""))
            continue
        if in_code:
            typ_lines.append(line)
            continue

        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2).strip()
            img_path = (work_dir / rel_path).resolve()
            if img_path.exists():
                typ_lines.extend(
                    [
                        "#figure(",
                        f'  image("{rel_path}", width: 85%),',
                        f"  caption: [{_escape_typst(caption or img_path.stem)}],",
                        ")",
                        "",
                    ]
                )
            continue

        if stripped.startswith("# "):
            continue  # 标题已在文首居中渲染
        elif stripped.startswith("## "):
            typ_lines.append(f"= {_escape_typst(stripped[3:].strip())}")
        elif stripped.startswith("### "):
            typ_lines.append(f"== {_escape_typst(stripped[4:].strip())}")
        elif stripped.startswith("#### "):
            typ_lines.append(f"=== {_escape_typst(stripped[5:].strip())}")
        elif stripped.startswith(("- ", "* ")):
            typ_lines.append(f"- {_escape_typst(_clean_inline_md(stripped[2:].strip()))}")
        elif not stripped:
            typ_lines.append("")
        else:
            typ_lines.append(_escape_typst(_clean_inline_md(stripped)))

    typ_path = work_dir / "paper.typ"
    typ_path.write_text("\n".join(typ_lines), encoding="utf-8")

    typst_bin = shutil.which("typst")
    if not typst_bin:
        return typ_path, None, "未检测到 typst 命令，已保存 paper.typ 源码（在 Mac 上运行 `brew install typst` 即可自动编译 PDF）。"

    pdf_path = work_dir / "paper.pdf"
    proc = subprocess.run(
        [typst_bin, "compile", str(typ_path), str(pdf_path)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode == 0 and pdf_path.exists():
        return typ_path, pdf_path, "Typst PDF 编译成功"
    return typ_path, None, f"Typst 编译失败: {(proc.stderr or proc.stdout)[:400]}"


def _escape_typst(text: str) -> str:
    for ch in ("#", "@", "<", ">", "$", "\\"):
        text = text.replace(ch, "\\" + ch)
    return text


def export_latex(
    markdown_text: str,
    work_dir: Path,
    *,
    title: str,
    language: str = "zh",
) -> Path:
    """导出标准可编译的 LaTeX 源码（paper.tex，支持 xelatex 编译）。"""
    doc_cls = "article" if language == "en" else "ctexart"
    tex_lines = [
        f"\\documentclass[a4paper,12pt]{{{doc_cls}}}",
        "\\usepackage{amsmath,amssymb,graphicx,booktabs,float,hyperref}",
        "\\usepackage[margin=2.5cm]{geometry}",
        f"\\title{{{_escape_latex(title)}}}",
        "\\date{\\today}",
        "\\begin{document}",
        "\\maketitle",
        "",
    ]

    in_code = False
    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            if not in_code:
                tex_lines.append("\\begin{verbatim}")
                in_code = True
            else:
                tex_lines.append("\\end{verbatim}")
                in_code = False
            continue
        if in_code:
            tex_lines.append(raw_line)
            continue

        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2).strip()
            tex_lines.extend(
                [
                    "\\begin{figure}[H]",
                    "  \\centering",
                    f"  \\includegraphics[width=0.85\\textwidth]{{{rel_path}}}",
                    f"  \\caption{{{_escape_latex(caption)}}}",
                    "\\end{figure}",
                    "",
                ]
            )
            continue

        if stripped.startswith("# "):
            continue
        elif stripped.startswith("## "):
            tex_lines.append(f"\\section{{{_escape_latex(stripped[3:].strip())}}}")
        elif stripped.startswith("### "):
            tex_lines.append(f"\\subsection{{{_escape_latex(stripped[4:].strip())}}}")
        elif stripped.startswith("#### "):
            tex_lines.append(f"\\subsubsection{{{_escape_latex(stripped[5:].strip())}}}")
        elif not stripped:
            tex_lines.append("")
        else:
            tex_lines.append(_escape_latex_preserve_math(stripped))

    tex_lines.append("\\end{document}")
    tex_path = work_dir / "paper.tex"
    tex_path.write_text("\n".join(tex_lines), encoding="utf-8")
    return tex_path


def _escape_latex(text: str) -> str:
    replacements = {
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def _escape_latex_preserve_math(text: str) -> str:
    # 保留 $...$ 与 $$...$$ 公式段，仅转义正文中的特殊字符
    parts = re.split(r"(\$\$[\s\S]+?\$\$|\$[^$]+?\$)", text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
        else:
            out.append(_escape_latex(_clean_inline_md(part)))
    return "".join(out)


def verify_paper(
    markdown_text: str,
    work_dir: Path,
    *,
    generated_figures: list[str],
    pdf_compiled: bool,
) -> dict[str, Any]:
    """自动执行论文成稿验收：检查缺失图片、占位符泄漏、章节结构与产物完整性。"""
    issues: list[str] = []
    warnings: list[str] = []

    referenced_imgs = [m.group(2).strip() for m in IMAGE_MD_RE.finditer(markdown_text)]
    missing_imgs = [
        img for img in referenced_imgs if not (work_dir / img).exists()
    ]
    if missing_imgs:
        issues.append(f"存在 {len(missing_imgs)} 处失效图片引用: {', '.join(missing_imgs)}")

    unreferenced_figs = [
        fig for fig in generated_figures if fig not in referenced_imgs
    ]
    if unreferenced_figs:
        warnings.append(
            f"有 {len(unreferenced_figs)} 张代码生成的图表未插入论文正文: {', '.join(unreferenced_figs[:5])}"
        )

    leaked = []
    for pat in PLACEHOLDER_PATTERNS:
        if re.search(pat, markdown_text, flags=re.IGNORECASE):
            leaked.append(pat)
    if leaked:
        warnings.append(f"正文检测到疑似未替换占位符: {', '.join(leaked)}")

    word_count = len(re.sub(r"\s+", "", markdown_text))
    if word_count < 800:
        warnings.append(f"论文字数偏短（约 {word_count} 字），建议检查各子题是否完整撰写。")

    artifacts = [
        name
        for name in ("paper.md", "paper.docx", "paper.typ", "paper.pdf", "paper.tex", "notebook.ipynb")
        if (work_dir / name).exists()
    ]

    passed = len(issues) == 0
    return {
        "passed": passed,
        "word_count": word_count,
        "referenced_figures": len(referenced_imgs),
        "generated_figures": len(generated_figures),
        "pdf_compiled": pdf_compiled,
        "artifacts": artifacts,
        "issues": issues,
        "warnings": warnings,
    }
