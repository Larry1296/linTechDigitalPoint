import { expect, test } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { cwd } from "node:process";
import { FAQS, PUBLIC_PAGES, applyPage, llmsText, notFoundPage, isCrawler, pageHref, pageUrl, sectionOf, sitemapXml, tabTitle } from "./publicPages";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const html = read("../../index.html");

test("index.html carries the home page's tags exactly as the build writes them", () => {
  expect(applyPage(html, PUBLIC_PAGES[0])).toBe(html);
});

test("each public page gets its own title, description, links and text", () => {
  const pricing = applyPage(html, PUBLIC_PAGES.find((page) => page.path === "/pricing"));
  expect(pricing).toContain("<title>Pricing: POS &amp; Inventory Software Kenya | DukaFlow</title>");
  expect(pricing).toContain('<link rel="canonical" href="https://dukaflow.co.ke/pricing/" />');
  expect(pricing).toContain('<meta property="og:url" content="https://dukaflow.co.ke/pricing/" />');
  expect(pricing).toContain("<h1>DukaFlow pricing</h1>");
  expect(pricing).not.toContain("<h1>DukaFlow: POS");
  expect(pricing).toContain('content="https://dukaflow.co.ke/og-image.png"');
});

test("a missing tag stops the build instead of publishing a page with the wrong tags", () => {
  expect(() => applyPage(html.replace(/<link rel="canonical"[^>]*>/, ""), PUBLIC_PAGES[1])).toThrow(/missing/);
});

test("the sitemap lists exactly the public pages, dated the day it is built, and robots.txt keeps crawlers out of the workspace", () => {
  const sitemap = sitemapXml("2026-11-29");
  const listed = [...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1]);
  expect(listed).toEqual(PUBLIC_PAGES.map((page) => pageUrl(page.path)));
  expect(listed).toContain("https://dukaflow.co.ke/faq/");
  expect([...sitemap.matchAll(/<lastmod>([^<]+)<\/lastmod>/g)].every((match) => match[1] === "2026-11-29")).toBe(true);
  const robots = read("../../public/robots.txt");
  for (const path of ["/admin", "/r/", "/reset-password"]) expect(robots).toContain(`Disallow: ${path}`);
  expect(robots).toContain("Allow: /llms.txt");
  expect(robots).toContain("Sitemap: https://dukaflow.co.ke/sitemap.xml");
});

test("each public page has a title under 60 characters and a description under 160, all different", () => {
  for (const page of PUBLIC_PAGES) {
    expect(page.title.length, page.path).toBeLessThan(60);
    expect(page.description.length, page.path).toBeLessThan(160);
  }
  expect(new Set(PUBLIC_PAGES.map((page) => page.title)).size).toBe(PUBLIC_PAGES.length);
  expect(new Set(PUBLIC_PAGES.map((page) => page.description)).size).toBe(PUBLIC_PAGES.length);
});

test("the home page carries Organization and SoftwareApplication data; the pricing and FAQ pages carry their questions", () => {
  const blocks = (page) => [...applyPage(html, page).matchAll(/<script type="application\/ld\+json">([^<]+)<\/script>/g)].map((match) => JSON.parse(match[1]));
  const home = blocks(PUBLIC_PAGES[0]);
  expect(home.map((block) => block["@type"])).toEqual(["Organization", "SoftwareApplication"]);
  expect(home[1]).toMatchObject({ applicationCategory: "BusinessApplication", operatingSystem: "Web", areaServed: { name: "Kenya" } });
  expect(home[1].offers.map((offer) => [offer.price, offer.priceCurrency])).toEqual([["0", "KES"], ["500", "KES"], ["1000", "KES"]]);
  for (const path of ["/pricing", "/faq"]) {
    const [faq] = blocks(PUBLIC_PAGES.find((page) => page.path === path));
    expect(faq["@type"]).toBe("FAQPage");
    expect(faq.mainEntity.map((q) => [q.name, q.acceptedAnswer.text])).toEqual(FAQS);
    // The same questions are in the page's own text, so the data matches what visitors see.
    for (const [question] of FAQS) expect(applyPage(html, PUBLIC_PAGES.find((page) => page.path === path))).toContain(question);
  }
  expect(FAQS.length).toBeGreaterThanOrEqual(6);
  expect(blocks(PUBLIC_PAGES.find((page) => page.path === "/about"))).toEqual([]);
});

test("the verification tags are written only when their codes are set", () => {
  expect(applyPage(html, PUBLIC_PAGES[0])).not.toContain("site-verification");
  const tagged = applyPage(html, PUBLIC_PAGES[0], { VITE_GOOGLE_SITE_VERIFICATION: "abc123", VITE_BING_SITE_VERIFICATION: "B1NG" });
  expect(tagged).toContain('<meta name="google-site-verification" content="abc123" />');
  expect(tagged).toContain('<meta name="msvalidate.01" content="B1NG" />');
});

test("llms.txt describes DukaFlow, its prices and links every public page; the 404 page is not indexed", () => {
  const text = llmsText();
  expect(text.startsWith("# DukaFlow\n")).toBe(true);
  expect(text).toContain("KES 500 a month");
  for (const page of PUBLIC_PAGES) expect(text).toContain(pageUrl(page.path));
  const missing = notFoundPage(html);
  expect(missing).toContain('<meta name="robots" content="noindex" />');
  expect(missing).toContain("<h1>Page not found</h1>");
  expect(missing).not.toContain('rel="canonical"');
});

test("every page has exactly one h1, the HTML is in English and fits phones", () => {
  for (const page of PUBLIC_PAGES) {
    const out = applyPage(html, page);
    expect(out.match(/<h1>/g)).toHaveLength(1);
    expect(out).toContain('<html lang="en">');
    expect(out).toContain('<meta name="viewport"');
  }
});

test("the public section pages are linked with a trailing slash and open at their section", () => {
  expect(pageHref("/")).toBe("/");
  expect(pageHref("/pricing")).toBe("/pricing/");
  expect(sectionOf("/pricing/")).toBe("pricing");
  expect(sectionOf("/pricing")).toBe("pricing");
  expect(sectionOf("/")).toBeNull();
  expect(sectionOf("/admin/pos")).toBeNull();
});

test("no link in the app points at a section page without its slash (the host would answer with the home page)", () => {
  const files = [];
  const walk = (dir) => readdirSync(dir).forEach((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path);
    else if (/\.jsx?$/.test(name) && !/\.test\.jsx?$/.test(name)) files.push(path);
  });
  walk(join(cwd(), "src"));
  expect(files.length).toBeGreaterThan(50);
  const sections = PUBLIC_PAGES.filter((page) => page.path !== "/").map((page) => page.path.slice(1)).join("|");
  const wrong = new RegExp(`(?:to|href)=["'{\`]+/(?:#)?(?:${sections})(?:["'\`#?])`);
  const offenders = files.filter((file) => wrong.test(readFileSync(file, "utf8")));
  expect(offenders).toEqual([]);
});

test("people see just DukaFlow in the tab; search engines and link previews keep the page's long title", () => {
  const pricing = PUBLIC_PAGES.find((page) => page.path === "/pricing");
  const chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36";
  expect(tabTitle(pricing, chrome)).toBe("DukaFlow");
  expect(tabTitle(pricing, "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)")).toBe(pricing.title);
  expect(tabTitle(pricing, "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0) Chrome/116.0 Safari/537.36")).toBe(pricing.title);
  expect(tabTitle(pricing, "WhatsApp/2.23.20.0 A")).toBe(pricing.title);
  expect(isCrawler("facebookexternalhit/1.1")).toBe(true);
});
