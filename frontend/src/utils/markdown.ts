import { marked } from "marked";
import katex from "katex";
import DOMPurify from "dompurify";
import { buildApiUrl, encodeRelPath } from "@/api/client";

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * 将包含 LaTeX 数学公式与相对图片路径的 Markdown 安全渲染为 HTML（含 DOMPurify 防 XSS）。
 */
export function renderPaperMarkdown(
  markdown: string,
  taskId?: string,
  cacheKey?: number
): string {
  if (!markdown) return "";

  const mathPlaceholders: string[] = [];
  const stashMath = (tex: string, displayMode: boolean): string => {
    const idx = mathPlaceholders.length;
    try {
      mathPlaceholders.push(
        katex.renderToString(tex.trim(), {
          displayMode,
          throwOnError: false,
          strict: false,
        })
      );
    } catch {
      mathPlaceholders.push(escapeHtml(tex));
    }
    // 使用纯字母数字占位符，避免 CommonMark 将标点符号误判导致 **$x$** 加粗语法错乱
    return `KMATHBLOCK${idx}K`;
  };

  // 1. 先保护围栏代码块与行内反引号代码，避免内部 $ 或示例图片语法被误改
  const codePlaceholders: string[] = [];
  const stashCode = (match: string): string => {
    const idx = codePlaceholders.length;
    codePlaceholders.push(match);
    return `KCODEBLOCK${idx}K`;
  };

  let text = markdown.replace(/```[\s\S]*?```/g, stashCode);
  text = text.replace(/`[^`\n]+`/g, stashCode);

  // 2. 提取块级公式 $$...$$ 与 \[...\]
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => stashMath(tex, true));
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => stashMath(tex, true));

  // 3. 提取行内公式 \(...\) 与严格边界 $...$（避开货币金额如 $12 million 和转义 \$）
  text = text.replace(/\\\((.+?)\\\)/g, (_, tex) => stashMath(tex, false));
  text = text.replace(
    /(?<!\\)(?<!\$)\$(?!\$)(?!\s)([^$\n]+?)(?<!\s)(?<!\\)\$(?!\$)(?!\d)/g,
    (_, tex) => stashMath(tex, false)
  );

  // 4. 在代码保护状态下重写相对图片路径（含 URL 编码与版本号防缓存）
  if (taskId) {
    const suffix = cacheKey ? `?v=${cacheKey}` : "";
    text = text.replace(
      /!\[([^\]]*)\]\((?!https?:\/\/|data:)([^)\s]+)(?:\s+"([^"]*)")?\)/g,
      (_, alt, relPath, title) => {
        const encoded = encodeRelPath(String(relPath));
        const url = buildApiUrl(`/api/tasks/${taskId}/files/raw/${encoded}${suffix}`);
        const titlePart = title ? ` "${title}"` : "";
        return `![${alt}](${url}${titlePart})`;
      }
    );
  }

  // 5. 还原代码块后再交给 marked 解析
  text = text.replace(
    /KCODEBLOCK(\d+)K/g,
    (_, i) => codePlaceholders[Number(i)] || ""
  );

  let html = marked.parse(text, { gfm: true, breaks: true }) as string;

  // 6. 还原 KaTeX 渲染片段并执行 DOMPurify 清洗
  html = html.replace(
    /KMATHBLOCK(\d+)K/g,
    (_, i) => mathPlaceholders[Number(i)] || ""
  );

  return DOMPurify.sanitize(html, {
    ADD_TAGS: [
      "math",
      "semantics",
      "mrow",
      "mi",
      "mo",
      "mn",
      "msup",
      "msub",
      "msubsup",
      "mfrac",
      "msqrt",
      "mroot",
      "mtext",
      "mspace",
      "mtable",
      "mtr",
      "mtd",
      "annotation",
      "svg",
      "path",
      "line",
      "rect",
    ],
    ADD_ATTR: [
      "style",
      "class",
      "aria-hidden",
      "xmlns",
      "encoding",
      "viewBox",
      "d",
      "width",
      "height",
      "preserveAspectRatio",
      "mathvariant",
      "stretchy",
      "fence",
      "separator",
      "lspace",
      "rspace",
    ],
  });
}
