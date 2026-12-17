// Customers' PDFs joined into one, or some of their pages taken out, by the browser itself: nothing goes to the server.

const load = async () => (await import("@cantoo/pdf-lib")).PDFDocument;
const problem = (message, locked = false) => Object.assign(new Error(message), { locked });

async function open(file, password) {
  const [PDFDocument, bytes] = await Promise.all([load(), file.arrayBuffer()]);
  try {
    // An empty password also opens a PDF that anyone may read but that is locked against copying.
    return await PDFDocument.load(bytes, { password, updateMetadata: false });
  } catch (err) {
    if (/needs password/i.test(err.message)) throw problem("This PDF is locked. Type its password.", true);
    if (/password/i.test(err.message)) throw problem("That is not its password. Try again.", true);
    throw problem("This file cannot be read as a PDF. It may be damaged.");
  }
}

/** How many pages it has. Fails, in plain words, when it is damaged, or with `locked` when it needs its password. */
export async function countPages(file, password = "") {
  const pages = (await open(file, password)).getPageCount();
  if (!pages) throw problem("This PDF has no pages.");
  return pages;
}

// What was filled in on a form is made part of the page, or it could be lost when the page moves to another PDF.
async function ready(file, password) {
  const pdf = await open(file, password);
  try {
    const form = pdf.getForm();
    if (form.getFields().length) form.flatten();
    return pdf;
  } catch {
    return open(file, password); // half changed: taken as it was
  }
}

/** Makes the PDFs. parts: [{ file, password, pages: [1, 2, …] }], in order. One PDF of all, or one for each page. */
export async function makePdfs(parts, { each = false, title = "", onPage } = {}) {
  const PDFDocument = await load();
  const made = [];
  const finish = async (pdf, part, page) => { made.push({ part, page, blob: new Blob([await pdf.save()], { type: "application/pdf" }) }); };
  const whole = each ? null : await PDFDocument.create();
  if (title) whole?.setTitle(title);
  let count = 0;
  for (const [n, { file, password, pages }] of parts.entries()) {
    const from = await ready(file, password);
    if (whole) {
      for (const page of await whole.copyPages(from, pages.map((page) => page - 1))) whole.addPage(page);
      onPage?.(count += pages.length);
    } else for (const page of pages) {
      const single = await PDFDocument.create();
      single.addPage((await single.copyPages(from, [page - 1]))[0]);
      await finish(single, n, page);
      onPage?.(count += 1);
    }
  }
  if (whole) await finish(whole);
  return made;
}

/** "1-3, 5" as page numbers, in page order. "8-" goes to the end. */
export function readPages(text, count) {
  const pages = new Set();
  for (const part of String(text).replace(/\s*[-–]\s*/g, "-").split(/[,;\s]+/).filter(Boolean)) {
    const found = part.match(/^(\d+)(?:(-)(\d*))?$/);
    if (!found) return { pages: [], error: "Write the pages like 1-3, 5." };
    const first = Number(found[1]);
    const last = !found[2] ? first : found[3] ? Number(found[3]) : count;
    if (first < 1 || last > count) return { pages: [], error: `It has ${count} ${count === 1 ? "page" : "pages"} only.` };
    if (last < first) return { pages: [], error: `Write ${last}-${first}, the smaller page first.` };
    for (let page = first; page <= last; page += 1) pages.add(page);
  }
  return { pages: [...pages].sort((a, b) => a - b), error: "" };
}

/** [1, 2, 3, 5] as "1-3, 5". */
export function writePages(pages) {
  const runs = [];
  for (const page of [...pages].sort((a, b) => a - b)) {
    if (runs.at(-1)?.[1] === page - 1) runs.at(-1)[1] = page; else runs.push([page, page]);
  }
  return runs.map(([first, last]) => (first === last ? `${first}` : `${first}-${last}`)).join(", ");
}
