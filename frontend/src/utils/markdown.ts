import { marked } from "marked";
import katex from "katex";
import { buildApiUrl } from "@/api/client";

/**
 * 将包含 LaTeX 数学公式与相对图片路径的 Markdown 渲染为安全美观的 HTML。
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
      mathPlaceholders.push(tex);
    }
    return `@@MATH_BLOCK_${idx}@@`;
  };

  // 先保护代码块，防止代码块内的 $ 被误判为公式
  const codePlaceholders: string[] = [];
  let text = markdown.replace(/```[\s\S]*?```/g, (match) => {
    const idx = codePlaceholders.length;
    codePlaceholders.push(match);
    return `@@CODE_FENCE_${idx}@@`;
  });

  // 提取块级公式 $$...$$ 与 \[...\]
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => stashMath(tex, true));
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => stashMath(tex, true));

  // 提取行内公式 $...$ 与 \(...\)
  text = text.replace(/\\\((.+?)\\\)/g, (_, tex) => stashMath(tex, false));
  text = text.replace(/(?<!\$)\$(?!\$)([^$\n]+?)\$(?!\$)/g, (_, tex) =>
    stashMath(tex, false)
  );

  // 还原代码块
  text = text.replace(/@@CODE_FENCE_(\d+)@@/g, (_, i) => codePlaceholders[Number(i)]);

  // 重写相对图片路径为后端真实静态资源地址（带版本号参数，确保重绘图表立即刷新）
  if (taskId) {
    const suffix = cacheKey ? `?v=${cacheKey}` : "";
    text = text.replace(
      /!\[([^\]]*)\]\((?!https?:\/\/|data:)([^)]+)\)/g,
      (_, alt, relPath) => {
        const cleanRel = String(relPath).trim().replace(/^\.\//, "");
        const url = buildApiUrl(
          `/api/tasks/${taskId}/files/raw/${cleanRel}${suffix}`
        );
        return `![${alt}](${url})`;
      }
    );
  }

  let html = marked.parse(text, { gfm: true, breaks: true }) as string;

  // 还原 KaTeX 渲染结果
  html = html.replace(
    /@@MATH_BLOCK_(\d+)@@/g,
    (_, i) => mathPlaceholders[Number(i)] || ""
  );
  return html;
}
