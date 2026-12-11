import { apiUrl } from "../api/client";
import { businessInitials } from "./initials";
// Presentation only. Backend authorization always uses validated session membership.
let organization = null;
// The opening screen (index.html) is drawn before the app starts, so the business's name and logo are kept on the device
// for it: inside a business it shows the business's own logo, not DukaFlow's. Signed out, it is forgotten.
export const SPLASH_BRAND_KEY = "dukaflow.splashBrand";
export function setBusinessPresentation(value) {
  organization = value || null;
  try {
    if (organization) localStorage.setItem(SPLASH_BRAND_KEY, JSON.stringify(splashBrand()));
    else localStorage.removeItem(SPLASH_BRAND_KEY);
  } catch { /* Storage may be disabled. */ }
}
// The business as its loading screen shows it: the logo made for dark backgrounds (the screen is dark blue), else its initials.
export function splashBrand() {
  if (!organization) return null;
  const logo = organization.logo_dark_url || organization.logo_url || "";
  return { name: organization.name || "", logo: logo ? apiUrl(logo) : "", initials: businessInitials(organization.name || "") };
}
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
