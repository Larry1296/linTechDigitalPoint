// The public pages search engines and link previews (WhatsApp, Facebook, LinkedIn, X) may read.
// One list serves the router, the title kept in the browser tab, and the build, which writes each page
// as its own HTML file with its own title, description and plain text (see seoPages in vite.config.js).
// Everything said here must be true of the product: it is taken from the live plans and the home page.
export const SITE_URL = "https://dukaflow.co.ke";
// What the browser tab (and the installed app's window) reads for people. Each page's HTML keeps its own long title,
// and search engines and link-preview bots run the page's script too, so they are left on that long title.
export const TAB_TITLE = "DukaFlow";
const CRAWLER = /bot|crawl|spider|slurp|google|bing|yandex|baidu|duckduck|facebookexternalhit|whatsapp|telegram|linkedin|twitter|skype|discord|slack|embedly|lighthouse|headless/i;
export const isCrawler = (userAgent = "") => CRAWLER.test(userAgent);
export function tabTitle(page, userAgent = globalThis.navigator?.userAgent) {
  return isCrawler(userAgent) ? page.title : TAB_TITLE;
}

// The questions people ask before signing up. Shown on the public page (FAQ section) and in each page's HTML, and given
// to search engines as FAQPage structured data, so the three always say the same thing. Every answer is true of the
// product (confirmed by the owner, 2026-11-29).
export const FAQS = [
  ["Does DukaFlow accept M-Pesa?",
    "Yes. Every sale records how it was paid: cash, M-Pesa, bank or a mix. Once you connect your Lipa na M-Pesa till in Settings, the till sends the payment prompt straight to the customer's phone."],
  ["Can I use it for my M-Pesa agent business?",
    "Yes. The M-Pesa agent desk records deposits, withdrawals and airtime, keeps the float and cash for each shift, and works out the commission Safaricom owes you."],
  ["Can staff have their own logins?",
    "Yes. Each employee gets their own login and sees only the pages the owner ticks for them. Staff roles are part of the Pro plan."],
  ["Does it support multiple branches?",
    "Yes, on the Pro plan. You run more than one branch from one account and switch between them at the top of the workspace."],
  ["Can I track customer credit (deni)?",
    "Yes. Sell on credit to a named customer, record what they pay as it comes in, and see who owes you and how much."],
  ["How much does DukaFlow cost?",
    "The first month is free. After that, Basic is KES 500 a month and Pro, with every feature including reports, more than one branch and staff roles, is KES 1,000 a month."],
  ["How do I pay?",
    "Monthly by M-Pesa. In your workspace, open Subscription, enter your M-Pesa number and approve the prompt on your phone."],
  ["Is there a free trial?",
    "Yes. The first month is free on the plan you choose. After that you pay monthly by M-Pesa and can change plan any time."],
];

const faqText = FAQS.map(([question, answer]) => `${question} ${answer}`);

export const PUBLIC_PAGES = [
  {
    path: "/",
    title: "POS System Kenya with M-Pesa & Stock | DukaFlow",
    description: "DukaFlow is a POS system for Kenyan shops: M-Pesa payments, duka stock management, M-Pesa agent records and customer credit (deni). First month free.",
    heading: "DukaFlow: POS, inventory and M-Pesa for Kenyan businesses",
    text: [
      "DukaFlow brings your stock, counter sales, services and business records into one workspace. Record cash and M-Pesa payments with each sale, run an M-Pesa agency, keep track of what customers owe, and see your sales, expenses and profit in reports built from your own records.",
      "Give each member of staff their own sign-in and role, and run more than one branch. The first month is free; after that plans start at KES 500 a month, paid by M-Pesa.",
    ],
    priority: "1.0",
  },
  {
    path: "/features",
    title: "M-Pesa POS, Duka Stock & Agent Records | DukaFlow",
    description: "Sell with an M-Pesa POS, manage duka stock across shelves, keep M-Pesa agent records and track customer credit (deni), expenses and profit in one app.",
    heading: "DukaFlow features",
    text: [
      "Point of sale and receipts, with cash and M-Pesa payments recorded on each sale. Products and stock, with shelves and locations and a history of every delivery received.",
      "Services and jobs, menu and kitchen for eateries, rooms and guests' bills, M-Pesa agency, M-KOPA phones, customers and credit, expenses, profit and loss and balance sheet, more than one branch, staff accounts and roles, and chama management.",
    ],
    priority: "0.8",
  },
  {
    path: "/pricing",
    title: "Pricing: POS & Inventory Software Kenya | DukaFlow",
    description: "Inventory software for Kenya from KES 500 a month. The first month is free, then Basic is KES 500 or Pro KES 1,000 a month, paid by M-Pesa.",
    heading: "DukaFlow pricing",
    text: [
      "The first month is free on the plan you choose. After that, Basic is KES 500 a month and Pro, with every feature including reports, more than one branch and staff roles, is KES 1,000 a month.",
      "Plans are paid monthly by M-Pesa, and you can change plan any time.",
      ...faqText,
    ],
    faq: true,
    priority: "0.8",
  },
  {
    path: "/faq",
    title: "DukaFlow FAQ: M-Pesa POS, Stock & Deni Tracking",
    description: "Answers about DukaFlow: M-Pesa payments, M-Pesa agent records, staff logins, branches, customer credit (deni), pricing and how to pay.",
    heading: "DukaFlow: frequently asked questions",
    text: faqText,
    faq: true,
    priority: "0.7",
  },
  {
    path: "/about",
    title: "About DukaFlow: Duka Stock Management App, Kenya",
    description: "DukaFlow is a duka stock management app and POS made for Kenyan shops, service counters and M-Pesa agents, with each business's records kept private.",
    heading: "About DukaFlow",
    text: [
      "DukaFlow is made for businesses that sell and serve: retail shops, service counters, eateries, lodgings and mixed businesses. Stock, sales, services and payments share the same records, so a sale or a delivery shows up everywhere it matters.",
      "Each business has its own private workspace. Its products, transactions and reports stay inside it.",
    ],
    priority: "0.5",
  },
  {
    path: "/contact",
    title: "Contact DukaFlow: POS System Kenya Support",
    description: "Get help with DukaFlow, the POS system for Kenya: set up your business workspace, or sign in to the one you already have.",
    heading: "Contact DukaFlow",
    text: [
      "Questions about DukaFlow? Ask the assistant on our home page, or sign in to your workspace.",
      "New here? Register your business and the first month is free.",
    ],
    priority: "0.5",
  },
];

export const PUBLIC_PATHS = PUBLIC_PAGES.map((page) => page.path);

// Every page but the home page is linked with a trailing slash (/pricing/): the host answers /pricing/ with that page's
// own HTML, but sends /pricing (no slash) to the home page's. The router accepts both.
export const pageHref = (path) => (path === "/" ? "/" : `${path}/`);

export const pageUrl = (path) => SITE_URL + pageHref(path);

// The public pages other than home are sections of the one public page: /pricing/ opens it at #pricing.
export function sectionOf(pathname) {
  const path = pathname.replace(/\/+$/, "");
  return path && PUBLIC_PATHS.includes(path) ? path.slice(1) : null;
}

const escape = (value) => value.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Structured data (JSON-LD) for search engines: who makes DukaFlow and what it is on the home page, and the questions
// and answers on the pages that show them.
export function structuredData(page) {
  const blocks = [];
  if (page.path === "/") {
    blocks.push({
      "@context": "https://schema.org", "@type": "Organization", name: "DukaFlow", url: `${SITE_URL}/`, logo: `${SITE_URL}/logo.png`,
      contactPoint: { "@type": "ContactPoint", contactType: "customer support", url: pageUrl("/contact"), areaServed: "KE", availableLanguage: "en" },
    }, {
      "@context": "https://schema.org", "@type": "SoftwareApplication", name: "DukaFlow", url: `${SITE_URL}/`,
      applicationCategory: "BusinessApplication", operatingSystem: "Web", description: page.description, areaServed: { "@type": "Country", name: "Kenya" },
      offers: [
        { "@type": "Offer", name: "First month free", price: "0", priceCurrency: "KES", description: "The first month is free on the plan you choose." },
        { "@type": "Offer", name: "Basic", price: "500", priceCurrency: "KES",
          priceSpecification: { "@type": "UnitPriceSpecification", price: "500", priceCurrency: "KES", unitText: "MONTH" } },
        { "@type": "Offer", name: "Pro", price: "1000", priceCurrency: "KES",
          priceSpecification: { "@type": "UnitPriceSpecification", price: "1000", priceCurrency: "KES", unitText: "MONTH" } },
      ],
    });
  }
  if (page.faq) {
    blocks.push({ "@context": "https://schema.org", "@type": "FAQPage", mainEntity: FAQS.map(([question, answer]) => (
      { "@type": "Question", name: question, acceptedAnswer: { "@type": "Answer", text: answer } })) });
  }
  // "<" written as \u003c, so no answer can ever close the script tag early.
  return blocks.map((block) => `<script type="application/ld+json">${JSON.stringify(block).replace(/</g, "\\u003c")}</script>`).join("\n    ");
}

// The Search Console and Bing verification tags, written only when their codes are set at build time
// (VITE_GOOGLE_SITE_VERIFICATION and VITE_BING_SITE_VERIFICATION on the static site).
export function verificationTags(env = {}) {
  const tags = [];
  if (env.VITE_GOOGLE_SITE_VERIFICATION) tags.push(`<meta name="google-site-verification" content="${escape(String(env.VITE_GOOGLE_SITE_VERIFICATION).trim())}" />`);
  if (env.VITE_BING_SITE_VERIFICATION) tags.push(`<meta name="msvalidate.01" content="${escape(String(env.VITE_BING_SITE_VERIFICATION).trim())}" />`);
  return tags.join("\n    ");
}

// Writes one page's title, description, links and plain text into the built index.html.
// Every tag it changes must be present, or the build stops rather than publish a page with the wrong tags.
export function applyPage(html, page, env = {}) {
  const title = escape(page.title);
  const description = escape(page.description);
  const url = escape(pageUrl(page.path));
  const swaps = [
    [/<title>[^<]*<\/title>/, `<title>${title}</title>`],
    [/(<meta name="description" content=")[^"]*(")/, `$1${description}$2`],
    [/(<meta property="og:url" content=")[^"]*(")/, `$1${url}$2`],
    [/(<meta property="og:title" content=")[^"]*(")/, `$1${title}$2`],
    [/(<meta property="og:description" content=")[^"]*(")/, `$1${description}$2`],
    [/(<meta name="twitter:title" content=")[^"]*(")/, `$1${title}$2`],
    [/(<meta name="twitter:description" content=")[^"]*(")/, `$1${description}$2`],
    [/(<link rel="canonical" href=")[^"]*(")/, `$1${url}$2`],
    [/(<!-- head-extra -->)[\s\S]*?(<!-- \/head-extra -->)/, `$1${[structuredData(page), verificationTags(env)].filter(Boolean).map((tag) => `\n    ${tag}`).join("")}\n    $2`],
    [/(<!-- page-text -->)[\s\S]*?(<!-- \/page-text -->)/,
      `$1\n      <h1>${escape(page.heading)}</h1>\n${page.text.map((line) => `      <p>${escape(line)}</p>`).join("\n")}\n      $2`],
  ];
  return swaps.reduce((out, [pattern, replacement]) => {
    if (!pattern.test(out)) throw new Error(`index.html is missing the tag for ${pattern}`);
    return out.replace(pattern, replacement);
  }, html);
}

// sitemap.xml, written at each build, so every public page is listed and its date is the day the site was built.
export function sitemapXml(day) {
  const urls = PUBLIC_PAGES.map((page) => `  <url><loc>${pageUrl(page.path)}</loc><lastmod>${day}</lastmod><priority>${page.priority}</priority></url>`);
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls.join("\n")}\n</urlset>\n`;
}

// llms.txt: what DukaFlow is, in plain words, for AI assistants (https://llmstxt.org).
export function llmsText() {
  const link = (path, words) => `- [${PUBLIC_PAGES.find((page) => page.path === path).heading}](${pageUrl(path)}): ${words}`;
  return `# DukaFlow

> DukaFlow is a web app for Kenyan businesses: a point of sale (POS) with M-Pesa, duka stock management, an M-Pesa agent desk, customer credit (deni) tracking, expenses and profit reports. The first month is free; then Basic is KES 500 a month and Pro is KES 1,000 a month, paid by M-Pesa.

## Who it is for

Retail shops (dukas), hardware and electronics shops, service counters such as cyber cafes and print shops, eateries, lodgings, M-Pesa agents and mixed businesses in Kenya.

## Main features

- Point of sale with receipts; each sale records cash, M-Pesa, bank or a mix, and a connected Lipa na M-Pesa till sends the payment prompt to the customer's phone.
- Stock: products, shelves and locations, deliveries received from suppliers, stock counts and corrections.
- Services and jobs, such as printing and repairs, with their own prices and costs.
- M-Pesa agent desk: deposits, withdrawals, airtime, float and cash per shift, and commission.
- M-KOPA phone sales and commission.
- Customer credit (deni): sales on credit and payments as they come in.
- Expenses, money lent, investments, profit and loss, and balance sheet.
- Staff logins: each employee sees only the pages the owner allows (Pro plan); more than one branch (Pro plan).
- Chama (savings group) management.

## Pricing

- First month free on the plan you choose.
- Basic: KES 500 a month.
- Pro: KES 1,000 a month, with every feature including reports, more than one branch and staff roles.
- Paid monthly by M-Pesa; change plan any time.

## Pages

${link("/", "overview")}
${link("/features", "everything DukaFlow does")}
${link("/pricing", "plans and prices")}
${link("/faq", "common questions")}
${link("/about", "who it is made for")}
${link("/contact", "help and support")}

## Frequently asked questions

${FAQS.map(([question, answer]) => `### ${question}\n\n${answer}`).join("\n\n")}
`;
}

// 404.html: what the host sends, with status 404, for a page that does not exist. Not to be indexed.
export function notFoundPage(html) {
  return applyPage(html, { path: "/", title: "Page not found | DukaFlow", description: "This page does not exist on DukaFlow.",
    heading: "Page not found", text: ["This page does not exist. Go to the DukaFlow home page at https://dukaflow.co.ke/."] })
    .replace(/<link rel="canonical"[^>]*>\s*/, "")
    .replace("<meta name=\"viewport\"", "<meta name=\"robots\" content=\"noindex\" />\n    <meta name=\"viewport\"");
}
