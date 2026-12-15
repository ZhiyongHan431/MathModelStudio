"""数据文件自动探查模块：安全提取表格结构、字段类型、缺失率与样本（兼容重复列名与多编码）。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DATA_EXTENSIONS = {".csv", ".xlsx", ".xls", ".tsv", ".txt", ".json"}
INTERNAL_JSON_FILES = {"results.json", "verify_report.json"}


def inspect_workspace_data(work_dir: Path, max_preview_rows: int = 5) -> str:
    """扫描工作区中的数据文件并生成紧凑的结构化摘要，供建模与编程 Agent 参考。"""
    files = sorted(
        p
        for p in work_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in DATA_EXTENSIONS
        and p.name not in INTERNAL_JSON_FILES
    )
    if not files:
        return "（本次任务未上传外部数据文件，请基于题面给定参数或数值仿真开展建模。）"

    sections: list[str] = [f"共检测到 {len(files)} 个数据文件："]
    for file_path in files:
        ext = file_path.suffix.lower()
        size_kb = round(file_path.stat().st_size / 1024, 1)
        sections.append(f"\n### 文件: `{file_path.name}` ({size_kb} KB)")
        try:
            if ext in {".csv", ".tsv"}:
                sep = "\t" if ext == ".tsv" else ","
                df = _read_csv_safe(file_path, sep=sep)
                sections.append(_summarize_dataframe(df, max_preview_rows))
            elif ext in {".xlsx", ".xls"}:
                with pd.ExcelFile(file_path) as excel:
                    sections.append(f"- 工作表列表: {excel.sheet_names}")
                    for sheet in excel.sheet_names[:3]:
                        df = excel.parse(sheet)
                        sections.append(f"- Sheet `{sheet}`:")
                        sections.append(_summarize_dataframe(df, max_preview_rows))
            elif ext == ".json":
                text = file_path.read_text(encoding="utf-8", errors="ignore")[:1200]
                sections.append(f"```json\n{text}\n```")
            else:
                text = file_path.read_text(encoding="utf-8", errors="ignore")[:1200]
                sections.append(f"```text\n{text}\n```")
        except Exception as exc:
            sections.append(f"- 自动探查失败（可在 Python 中按需读取）: {exc}")

    return "\n".join(sections)


def _read_csv_safe(path: Path, sep: str = ",") -> pd.DataFrame:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin1"):
        try:
            return pd.read_csv(path, sep=sep, encoding=enc)
        except Exception:
            continue
    return pd.read_csv(path, sep=sep, encoding="utf-8", encoding_errors="ignore")


def _summarize_dataframe(df: pd.DataFrame, max_rows: int) -> str:
    rows, cols = df.shape
    col_info = []
    # 使用 iloc[:, idx] 按位置访问，兼容重复列名表头
    for idx in range(min(cols, 25)):
        col_name = df.columns[idx]
        series = df.iloc[:, idx]
        missing = int(series.isna().sum())
        col_info.append(f"`{col_name}` ({series.dtype}, 缺失:{missing})")
    if cols > 25:
        col_info.append(f"... 等共 {cols} 列")

    preview = df.head(max_rows).to_string(index=False, max_cols=12)
    return (
        f"- 维度: {rows} 行 × {cols} 列\n"
        f"- 字段: {', '.join(col_info)}\n"
        f"- 前 {min(rows, max_rows)} 行样例:\n```text\n{preview}\n```"
    )
