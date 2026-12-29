// Keep user-provided text and operational identities out of translation catalogs.
export const navigation = [
  ["overview","Overview"],["health","Health checks"],["portfolio","Portfolio"],["linear","Linear"],
  ["github","GitHub"],["activity","Activity"],["providers","Providers"],
  ["history","History"],["chat","Conversation"],["acceptance","Acceptance"],
  ["integrations","Integrations"],["audit","Audit"],["admin","Administration"],
  ["wallboard","Wallboard"]
] as const
const mode = new URLSearchParams(location.search).get("locale")
export const pseudo = mode === "en-XA" || mode === "ar-XB"
export const rtl = mode === "ar-XB"
export const translate = (key: string) => pseudo
  ? (rtl ? "［اختبار " : "［") + key.replace(/[aeiou]/gi,"$&$&") + "］" : key
export const formatNumber = new Intl.NumberFormat("en-AU")
export const countLabel = (n:number, one:string, other:string) =>
  formatNumber.format(n)+" "+translate(new Intl.PluralRules("en-AU").select(n)==="one"?one:other)
export function date(v:unknown) {
  if (typeof v!=="string" || !Number.isFinite(Date.parse(v))) return translate("Not observed")
  const saved=localStorage.getItem("uif-zone")
  const zone=saved==="local" || saved==="UTC"?saved:"Australia/Melbourne"
  return new Intl.DateTimeFormat("en-AU", {dateStyle:"medium",timeStyle:"short",
    ...(zone==="local"?{}:{timeZone:zone})}).format(new Date(v))
}
