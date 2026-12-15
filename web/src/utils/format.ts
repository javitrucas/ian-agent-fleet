/**
 * One way to show dates, money and numbers in the whole app (es-ES).
 * Always pass the timezone the data belongs to (the calendar's), never rely on the browser's.
 */
const LOCALE = "es-ES";

export function fmtNumber(n: number, digits = 0): string {
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(n);
}

/** 29,50 € / 0,31 $ — currency after the number, Spanish separators. */
export function fmtMoney(n: number, currency = "EUR", digits?: number): string {
  const d = digits ?? (Math.abs(n) < 1 && n !== 0 ? 3 : 2);
  return new Intl.NumberFormat(LOCALE, { style: "currency", currency, currencyDisplay: "narrowSymbol", minimumFractionDigits: d, maximumFractionDigits: d }).format(n);
}

function toDate(v: string | number | Date): Date {
  if (v instanceof Date) return v;
  if (typeof v === "number") return new Date(v < 1e12 ? v * 1000 : v);
  return new Date(v.length <= 10 ? `${v}T12:00:00` : v);
}

/** "mar 15 dic" */
export function fmtDay(v: string | number | Date, timeZone?: string): string {
  return toDate(v).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short", timeZone });
}

/** "17:00" */
export function fmtTime(v: string | number | Date, timeZone?: string): string {
  return toDate(v).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", timeZone });
}

/** "mar 15 dic, 17:00" */
export function fmtDayTime(v: string | number | Date, timeZone?: string): string {
  return `${fmtDay(v, timeZone)}, ${fmtTime(v, timeZone)}`;
}

/** "15 dic 2026" (date only, for tables and lists). */
export function fmtDate(v: string | number | Date, timeZone?: string): string {
  const d = toDate(v);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(LOCALE, { day: "numeric", month: "short", year: sameYear ? undefined : "numeric", timeZone });
}

const RTF = new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" });

/** "hace 5 min", "ayer", "el lunes"… falls back to fmtDate after a week. */
export function fmtRelative(v: string | number | Date): string {
  const d = toDate(v);
  const diff = (d.getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  if (abs < 60) return "ahora";
  if (abs < 3600) return RTF.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return RTF.format(Math.round(diff / 3600), "hour");
  if (abs < 7 * 86400) return RTF.format(Math.round(diff / 86400), "day");
  return fmtDate(d);
}

/** "1 nota" / "3 notas" */
export function plural(n: number, one: string, many: string): string {
  return `${fmtNumber(n)} ${n === 1 ? one : many}`;
}
