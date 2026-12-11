import DOMPurify from "dompurify";

/**
 * Sanitize model-generated SVG before inserting it into the page.
 * Strips <script>, event handlers (onload, onerror…), javascript: URLs and
 * <foreignObject> HTML, keeping only SVG presentation markup.
 */
export function sanitizeSvg(svg: string | null | undefined): string {
  if (!svg) return "";
  return DOMPurify.sanitize(svg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    FORBID_TAGS: ["foreignObject", "script", "style"],
  });
}

const SAFE_URL = /^(https?:|mailto:|#|\/(?!\/))/i;

/**
 * Deep-clone an ECharts option coming from the model, neutralising HTML sinks:
 * ECharts renders tooltip/label formatter strings and data names as HTML, and
 * `link`/`sublink` open URLs. Angle brackets are removed from every string and
 * non-http(s) links are dropped.
 */
export function sanitizeChartOption<T>(value: T, key = ""): T {
  if (typeof value === "string") {
    if ((key === "link" || key === "sublink") && !SAFE_URL.test(value.trim())) {
      return "" as unknown as T;
    }
    return value.replace(/[<>]/g, "") as unknown as T;
  }
  if (Array.isArray(value)) {
    return value.map((item) => sanitizeChartOption(item, key)) as unknown as T;
  }
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      if (typeof v === "function") continue;
      out[k] = sanitizeChartOption(v, k);
    }
    return out as T;
  }
  return value;
}

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}
