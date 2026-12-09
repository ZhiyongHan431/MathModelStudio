"""可选的 OpenAlex 学术文献检索工具（默认非必填，失败自动降级不中断主流程）。"""

from __future__ import annotations

import httpx


async def search_openalex_papers(
    query: str, *, email: str = "", limit: int = 3
) -> str:
    """异步查询 OpenAlex 公开学术库并返回格式化参考文献列表。"""
    params: dict[str, str | int] = {
        "search": query,
        "per-page": max(1, min(limit, 5)),
        "sort": "cited_by_count:desc",
    }
    if email.strip():
        params["mailto"] = email.strip()

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get("https://api.openalex.org/works", params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return f"[文献检索暂不可用，请跳过外部文献引用: {exc}]"

    results = data.get("results") or []
    if not results:
        return "[未检索到相关文献]"

    lines: list[str] = []
    for idx, item in enumerate(results, start=1):
        title = item.get("title") or "Untitled"
        year = item.get("publication_year") or ""
        authorships = item.get("authorships") or []
        authors = [
            a.get("author", {}).get("display_name", "")
            for a in authorships[:3]
            if a.get("author", {}).get("display_name")
        ]
        author_str = ", ".join(authors) + (" et al." if len(authorships) > 3 else "")
        venue = (
            (item.get("primary_location") or {})
            .get("source", {})
            or {}
        ).get("display_name", "")
        doi = item.get("doi") or ""
        lines.append(
            f"[{idx}] {author_str}. {title}. {venue} ({year}). {doi}".strip()
        )
    return "\n".join(lines)
