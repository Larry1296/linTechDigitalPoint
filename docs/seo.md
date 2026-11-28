# Search engines and AI assistants (dukaflow.co.ke)

dukaflow.co.ke is a Render **static site** (the React build in `client/dist`, behind Cloudflare). Django is a separate
service (`dukaflow-backend.onrender.com`) that the browser calls for `/api/...`; it never serves the public pages.

Everything search engines read is written into the HTML at build time by `seoPages` in `client/vite.config.js`, from
one list in `client/src/seo/publicPages.js`:

| Built file | What it is |
|---|---|
| `index.html`, `features/index.html`, `pricing/index.html`, `faq/index.html`, `about/index.html`, `contact/index.html` (and `features.html` …) | Each public page with its own `<title>`, description, canonical link, Open Graph and Twitter tags, `<h1>` and text. The home page carries Organization and SoftwareApplication JSON-LD; pricing and FAQ carry FAQPage JSON-LD matching the visible FAQ. |
| `sitemap.xml` | Every public page, `lastmod` = the day the site was built (Kenya time). |
| `llms.txt` | What DukaFlow is, for AI assistants (served as `text/plain`). |
| `404.html` | Sent with status 404 for pages that do not exist (`noindex`). |
| `robots.txt`, `logo.png`, `og-image.png` | From `client/public/`. |

To change a title, description or FAQ answer, edit `publicPages.js` only; the page, the structured data and llms.txt
follow. `npm test` checks lengths, that the FAQ data matches the visible questions, and that the sitemap lists every page.

## Render settings for the static site (dukaflow.co.ke)

### Environment variables (Settings → Environment), then redeploy

| Variable | Value |
|---|---|
| `VITE_GOOGLE_SITE_VERIFICATION` | The `content` value of the tag Google Search Console gives (HTML tag method), e.g. `abc123…` |
| `VITE_BING_SITE_VERIFICATION` | The `content` value of Bing Webmaster Tools' `msvalidate.01` tag |

Each tag is written into every page's `<head>` only when its variable is set. Verifying with a DNS TXT record in
Cloudflare instead also works and needs neither variable.

### Redirects and rewrites (Settings → Redirects/Rewrites)

Today one rule (`/*` → `/index.html`, rewrite) sends every path to the app, so a page that does not exist answers 200.
Replace it with these rules, in this order. Files that exist (the public pages, `sitemap.xml`, `llms.txt`, assets) are
always served first; anything not matched below gets `404.html` with status 404.

| Source | Destination | Action |
|---|---|---|
| `/features` | `/features/` | Redirect (301) |
| `/pricing` | `/pricing/` | Redirect (301) |
| `/faq` | `/faq/` | Redirect (301) |
| `/about` | `/about/` | Redirect (301) |
| `/contact` | `/contact/` | Redirect (301) |
| `/admin` | `/index.html` | Rewrite |
| `/admin/*` | `/index.html` | Rewrite |
| `/login` | `/index.html` | Rewrite |
| `/register` | `/index.html` | Rewrite |
| `/onboarding` | `/index.html` | Rewrite |
| `/select-business` | `/index.html` | Rewrite |
| `/reset-password` | `/index.html` | Rewrite |
| `/forgot-password` | `/index.html` | Rewrite |
| `/password-reset` | `/index.html` | Rewrite |
| `/r/*` | `/index.html` | Rewrite |

A new top-level route in `client/src/routes/AppRoutes.jsx` needs its own rewrite here.

### www

`www.dukaflow.co.ke` already answers with a 301 to `https://dukaflow.co.ke`, keeping the path and query (Render
custom domains with Cloudflare). Nothing to change.
