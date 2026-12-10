// Presentation only. Backend authorization always uses validated session membership.
let organization = null;
export function setBusinessPresentation(value) { organization = value || null; }
export function businessCurrency() { const code = organization?.currency || "KES"; return code === "KES" ? "KSh" : code; }
export function businessTimeZone() { return organization?.timezone || "Africa/Nairobi"; }
// Today's date and the time now where the business is, for form defaults. toISOString() gives the UTC date, which
// in Nairobi is still yesterday until 3 a.m., so a sale made then would fall outside "up to today".
export function businessToday(now = new Date()) { return new Intl.DateTimeFormat("en-CA", { timeZone: businessTimeZone() }).format(now); }
export function businessNow(now = new Date()) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: businessTimeZone(), year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now).replace(" ", "T");
}
export function businessName() { return organization?.name || ""; }
// A downloaded file's name starts with the business's own, so it is clear whose it is: lin-mart-products-template.xlsx.
export function businessFileName(name) {
  const prefix = String(organization?.slug || organization?.name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return prefix ? `${prefix}-${name}` : name;
}
// The business's name and contacts as the first lines of a CSV it downloads.
export function businessCsvHeading(title) {
  const contacts = [organization?.phone, organization?.email, String(organization?.address || "").split(/\s+/).filter(Boolean).join(" ")].filter(Boolean);
  return [organization?.name, contacts.join(" · "), title].filter(Boolean).map((line) => [line]).concat([[]]);
}
