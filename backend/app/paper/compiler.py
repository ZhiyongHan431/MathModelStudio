"""论文多格式编译导出（Word .docx / Typst .typ + PDF / LaTeX .tex）与自动质量验收。"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

IMAGE_MD_RE = re.compile(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
TABLE_SEP_CELL_RE = re.compile(r"^:?-{1,}:?$")

PLACEHOLDER_CHECKS: list[tuple[str, str]] = [
    (r"\bTODO\b", "TODO"),
    (r"\bTBD\b", "TBD"),
    (r"\bFIXME\b", "FIXME"),
    (r"待补充", "待补充"),
    (r"此处插入", "此处插入"),
    (r"xxx\.png", "xxx.png"),
]


def _resolve_contained_image(work_dir: Path, raw_rel: str) -> Path | None:
    """安全解析工作区内的图片路径，阻止路径穿越或指向外部符号链接。"""
    clean = raw_rel.strip().strip("<>").removeprefix("./")
    if not clean or clean.startswith(("http://", "https://", "data:")):
        return None
    root = work_dir.resolve()
    candidate = (root / clean).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate


def _split_table_row(line: str) -> list[str]:
    """拆分 Markdown 表格行，兼容单元格内转义管道符 \\|。"""
    inner = line.strip().strip("|")
    cells = re.split(r"(?<!\\)\|", inner)
    return [c.replace(r"\|", "|").strip() for c in cells]


def _is_table_separator(cells: list[str]) -> bool:
    non_empty = [c for c in cells if c]
    return bool(non_empty) and all(TABLE_SEP_CELL_RE.fullmatch(c) for c in non_empty)


def _clean_inline_md(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    return text


def export_docx(markdown_text: str, work_dir: Path, title: str = "数学建模论文") -> Path:
    """使用纯 Python (python-docx) 将 Markdown 论文转为内嵌图表、支持中文字体的 Word 文档。"""
    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Songti SC"
    normal_style.font.size = Pt(11)
    # 显式设置 Word 东亚字体属性，确保 macOS/Windows Word 正确渲染中文
    rpr = normal_style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        from docx.oxml import OxmlElement

        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "Songti SC")

    lines = markdown_text.splitlines()
    in_code_block = False
    code_lines: list[str] = []
    table_buffer: list[list[str]] = []

    def flush_code() -> None:
        nonlocal code_lines
        if code_lines:
            p = doc.add_paragraph()
            run = p.add_run("\n".join(code_lines))
            run.font.name = "Menlo"
            run.font.size = Pt(9)
            code_lines = []

    def flush_table() -> None:
        nonlocal table_buffer
        if not table_buffer:
            return
        rows = [r for r in table_buffer if not _is_table_separator(r)]
        if rows:
            col_count = max(len(r) for r in rows)
            table = doc.add_table(rows=len(rows), cols=col_count)
            table.style = "Table Grid"
            for r_idx, row in enumerate(rows):
                for c_idx in range(col_count):
                    val = _clean_inline_md(row[c_idx]) if c_idx < len(row) else ""
                    table.cell(r_idx, c_idx).text = val
            doc.add_paragraph()
        table_buffer = []

    for raw_line in lines:
        line = raw_line.rstrip()

        if line.strip().startswith("```"):
            flush_table()
            if in_code_block:
                flush_code()
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(line)
            continue

        if line.strip().startswith("|") and line.strip().endswith("|"):
            table_buffer.append(_split_table_row(line))
            continue
        else:
            flush_table()

        stripped = line.strip()
        if not stripped or re.fullmatch(r"-{3,}|\*{3,}", stripped):
            continue

        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2)
            img_path = _resolve_contained_image(work_dir, rel_path)
            if img_path and img_path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                try:
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.add_run().add_picture(str(img_path), width=Inches(5.6))
                    if caption:
                        cap_p = doc.add_paragraph(caption)
                        cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                except Exception:
                    doc.add_paragraph(f"[图表: {caption or img_path.name}]")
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

    if in_code_block:
        flush_code()
    flush_table()
    out_path = work_dir / "paper.docx"
    doc.save(str(out_path))
    return out_path


def _escape_typst(text: str) -> str:
    """安全转义 Typst 特殊字符（必须先转义反斜杠，避免二次转义破坏编译）。"""
    # 反斜杠必须排在第一位！
    for ch in ("\\", "#", "@", "<", ">", "$", "[", "]", "*", "_", "`", "~"):
        text = text.replace(ch, "\\" + ch)
    return text


def export_typst_and_pdf(
    markdown_text: str,
    work_dir: Path,
    *,
    title: str,
    language: str = "zh",
) -> tuple[Path, Path | None, str]:
    """生成自包含、高兼容 Typst 源码（含表格与图片）；若已安装 typst 则自动编译 paper.pdf。"""
    typ_lines: list[str] = [
        '#set page(paper: "a4", margin: (x: 2.5cm, y: 2.5cm), numbering: "1")',
        '#set text(font: ("Songti SC", "PingFang SC", "Microsoft YaHei", "SimSun", "SimHei", "Noto Serif CJK SC", "AR PL SungtiL GB", "Linux Libertine"), size: 11pt, lang: "'
        + ("en" if language == "en" else "zh")
        + '")',
        "#set par(leading: 0.8em, justify: true)",
        '#set heading(numbering: "1.1")',
        "",
        "#align(center)[",
        f'  #text(size: 18pt, weight: "bold")[{_escape_typst(title)}]',
        "]",
        "#v(1em)",
        "",
    ]

    in_code = False
    table_buffer: list[list[str]] = []

    def flush_typst_table() -> None:
        nonlocal table_buffer
        if not table_buffer:
            return
        rows = [r for r in table_buffer if not _is_table_separator(r)]
        if rows:
            col_count = max(len(r) for r in rows)
            typ_lines.append("#align(center)[")
            typ_lines.append(f"  #table(columns: {col_count}, stroke: 0.5pt + gray, inset: 6pt,")
            for row in rows:
                padded = row + [""] * (col_count - len(row))
                cells_str = ", ".join(
                    f"[{_escape_typst(_clean_inline_md(c))}]" for c in padded[:col_count]
                )
                typ_lines.append(f"    {cells_str},")
            typ_lines.append("  )")
            typ_lines.append("]")
            typ_lines.append("")
        table_buffer = []

    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_typst_table()
            in_code = not in_code
            typ_lines.append("```" + (stripped[3:] if in_code else ""))
            continue
        if in_code:
            typ_lines.append(line)
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            table_buffer.append(_split_table_row(stripped))
            continue
        else:
            flush_typst_table()

        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            typ_lines.append("#line(length: 100%, stroke: 0.4pt + luma(210))")
            typ_lines.append("")
            continue

        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2)
            img_path = _resolve_contained_image(work_dir, rel_path)
            if img_path:
                safe_rel = img_path.relative_to(work_dir.resolve()).as_posix()
                typ_lines.extend(
                    [
                        "#figure(",
                        f'  image("{safe_rel}", width: 85%),',
                        f"  caption: [{_escape_typst(caption or img_path.stem)}],",
                        ")",
                        "",
                    ]
                )
            continue

        if stripped.startswith("# "):
            continue
        elif stripped.startswith("## "):
            typ_lines.append(f"= {_escape_typst(stripped[3:].strip())}")
        elif stripped.startswith("### "):
            typ_lines.append(f"== {_escape_typst(stripped[4:].strip())}")
        elif stripped.startswith("#### "):
            typ_lines.append(f"=== {_escape_typst(stripped[5:].strip())}")
        elif stripped.startswith(("- ", "* ")):
            typ_lines.append(f"- {_escape_typst(_clean_inline_md(stripped[2:].strip()))}")
        elif re.match(r"^\d+\.\s+", stripped):
            item_txt = re.sub(r"^\d+\.\s+", "", stripped)
            typ_lines.append(f"+ {_escape_typst(_clean_inline_md(item_txt))}")
        elif not stripped:
            typ_lines.append("")
        else:
            typ_lines.append(_escape_typst(_clean_inline_md(stripped)))

    if in_code:
        typ_lines.append("```")
    flush_typst_table()

    typ_path = work_dir / "paper.typ"
    typ_path.write_text("\n".join(typ_lines), encoding="utf-8")

    typst_bin = shutil.which("typst")
    if not typst_bin:
        return typ_path, None, "未检测到 typst 命令，已保存 paper.typ 源码（安装 typst 后可自动编译 PDF）。"

    pdf_path = work_dir / "paper.pdf"
    run_kwargs: dict[str, Any] = {
        "cwd": str(work_dir),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 60,
        "check": False,
    }
    if sys.platform == "win32":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [typst_bin, "compile", str(typ_path), str(pdf_path)],
            **run_kwargs,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return typ_path, None, f"Typst 编译异常（已保留 paper.typ 与 Word 文档）: {exc}"

    if proc.returncode == 0 and pdf_path.exists():
        return typ_path, pdf_path, "Typst PDF 编译成功"
    return typ_path, None, f"Typst 编译未通过（已保留 paper.typ）: {(proc.stderr or proc.stdout)[:400]}"


def _escape_latex(text: str) -> str:
    """安全转义正文中的 LaTeX 特殊字符（先处理反斜杠）。"""
    text = text.replace("\\", r"\textbackslash{}")
    replacements = {
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "$": r"\$",
        "^": r"\textasciicircum{}",
        "~": r"\textasciitilde{}",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def _escape_latex_preserve_math(text: str) -> str:
    """保留行内/行间公式段 $...$ 与 $$...$$，仅转义公式外正文字符。"""
    parts = re.split(r"(\$\$[\s\S]+?\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$)", text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
        else:
            out.append(_escape_latex(_clean_inline_md(part)))
    return "".join(out)


def export_latex(
    markdown_text: str,
    work_dir: Path,
    *,
    title: str,
    language: str = "zh",
) -> Path:
    """导出标准可编译的 LaTeX 源码（paper.tex，支持多行公式、表格与图片校验）。"""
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
    in_display_math = False
    table_buffer: list[list[str]] = []

    def flush_tex_table() -> None:
        nonlocal table_buffer
        if not table_buffer:
            return
        rows = [r for r in table_buffer if not _is_table_separator(r)]
        if rows:
            col_count = max(len(r) for r in rows)
            tex_lines.extend(
                [
                    "\\begin{table}[H]",
                    "  \\centering",
                    f"  \\begin{{tabular}}{{{'l' * col_count}}}",
                    "    \\toprule",
                ]
            )
            for idx, row in enumerate(rows):
                padded = row + [""] * (col_count - len(row))
                cells_str = " & ".join(
                    _escape_latex_preserve_math(c) for c in padded[:col_count]
                )
                tex_lines.append(f"    {cells_str} \\\\")
                if idx == 0 and len(rows) > 1:
                    tex_lines.append("    \\midrule")
            tex_lines.extend(
                [
                    "    \\bottomrule",
                    "  \\end{tabular}",
                    "\\end{table}",
                    "",
                ]
            )
        table_buffer = []

    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            flush_tex_table()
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

        # 正确处理多行 $$ ... $$ 独立公式块，避免内部下划线/命令被错误转义
        if stripped == "$$":
            flush_tex_table()
            in_display_math = not in_display_math
            tex_lines.append("\\[" if in_display_math else "\\]")
            continue
        if in_display_math:
            tex_lines.append(raw_line)
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            table_buffer.append(_split_table_row(stripped))
            continue
        else:
            flush_tex_table()

        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            continue

        img_match = IMAGE_MD_RE.fullmatch(stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2)
            img_path = _resolve_contained_image(work_dir, rel_path)
            if img_path:
                safe_rel = img_path.relative_to(work_dir.resolve()).as_posix()
                tex_lines.extend(
                    [
                        "\\begin{figure}[H]",
                        "  \\centering",
                        f"  \\includegraphics[width=0.85\\textwidth]{{{safe_rel}}}",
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

    if in_code:
        tex_lines.append("\\end{verbatim}")
    if in_display_math:
        tex_lines.append("\\]")
    flush_tex_table()
    tex_lines.append("\\end{document}")

    tex_path = work_dir / "paper.tex"
    tex_path.write_text("\n".join(tex_lines), encoding="utf-8")
    return tex_path


def verify_paper(
    markdown_text: str,
    work_dir: Path,
    *,
    generated_figures: list[str],
    pdf_compiled: bool,
) -> dict[str, Any]:
    """自动执行论文成稿验收：忽略代码块，精准校验图片引用、占位符与产物完整性。"""
    issues: list[str] = []
    warnings: list[str] = []

    prose_only = FENCED_CODE_RE.sub("", markdown_text)
    raw_refs = [m.group(2).strip().removeprefix("./") for m in IMAGE_MD_RE.finditer(prose_only)]
    unique_refs = list(dict.fromkeys(raw_refs))

    valid_refs: list[str] = []
    missing_imgs: list[str] = []
    for ref in unique_refs:
        if _resolve_contained_image(work_dir, ref) is not None:
            valid_refs.append(ref)
        else:
            missing_imgs.append(ref)

    if missing_imgs:
        issues.append(f"存在 {len(missing_imgs)} 处失效图片引用: {', '.join(missing_imgs)}")

    norm_generated = [f.removeprefix("./") for f in generated_figures]
    unreferenced_figs = [fig for fig in norm_generated if fig not in valid_refs]
    if unreferenced_figs:
        warnings.append(
            f"有 {len(unreferenced_figs)} 张代码生成的图表未插入论文正文: {', '.join(unreferenced_figs[:5])}"
        )

    leaked = [
        label
        for pat, label in PLACEHOLDER_CHECKS
        if re.search(pat, prose_only, flags=re.IGNORECASE)
    ]
    if leaked:
        warnings.append(f"正文检测到疑似未替换占位符: {', '.join(leaked)}")

    word_count = len(re.sub(r"\s+", "", prose_only))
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
        "referenced_figures": len(valid_refs),
        "generated_figures": len(norm_generated),
        "pdf_compiled": pdf_compiled,
        "artifacts": artifacts,
        "issues": issues,
        "warnings": warnings,
    }
