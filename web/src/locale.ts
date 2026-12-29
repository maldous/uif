export { navigation } from "./messages/workbench.en-AU";
const mode = new URLSearchParams(location.search).get("locale");
export const pseudo = mode === "en-XA" || mode === "ar-XB";
export const rtl = mode === "ar-XB";
export const translate = (key: string) =>
  pseudo
    ? (rtl ? "［اختبار " : "［") + key.replace(/[aeiou]/gi, "$&$&") + "］"
    : key;
export const formatNumber = new Intl.NumberFormat("en-AU");
export const countLabel = (n: number, one: string, other: string) =>
  formatNumber.format(n) +
  " " +
  translate(new Intl.PluralRules("en-AU").select(n) === "one" ? one : other);
export function date(v: unknown, label?: string) {
  if (typeof v !== "string" || !Number.isFinite(Date.parse(v)))
    return translate("Not observed");
  const saved = localStorage.getItem("uif-zone");
  const zone =
    saved === "local" || saved === "UTC" ? saved : "Australia/Melbourne";
  const formatted = new Intl.DateTimeFormat("en-AU", {
    dateStyle: "medium",
    timeStyle: "short",
    ...(zone === "local" ? {} : { timeZone: zone }),
  }).format(new Date(v));
  return label ? `${translate(label)} ${formatted}` : formatted;
}

// Journal retries are epoch seconds. Provider observations may carry ISO strings.
export function retryTime(value: unknown): string | null {
  if (
    typeof value === "string" &&
    /^\d{4}-/.test(value) &&
    Number.isFinite(Date.parse(value))
  )
    return value;
  if (typeof value !== "number" || value <= 0) return null;
  const d = new Date(value * 1000);
  return Number.isFinite(d.getTime()) ? d.toISOString() : null;
}
