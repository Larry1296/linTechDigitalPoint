import { useRef, useState } from "react";
import { ArrowDown, ArrowUp, FolderOpen, X } from "lucide-react";
import { FormField } from "../../components/forms/FormField";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { canChooseFolder, safeName, saveBlob } from "./mediaFiles";
import { PdfPages } from "./PdfPages";
import { countPages, makePdfs, readPages, writePages } from "./pdfTools";
import "./media.css";
import "./pdf.css";

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

function Locked({ item, onOpen }) {
  const [password, setPassword] = useState("");
  return (
    <form className="pdfLocked" onSubmit={(event) => { event.preventDefault(); if (password) onOpen(password); }}>
      <FormField label={`Password of ${item.name}`}><input type="text" value={password} autoComplete="off" autoCapitalize="none" spellCheck="false" onChange={(event) => setPassword(event.target.value)} /></FormField>
      <button type="submit" disabled={!password}>Open</button>
    </form>
  );
}

// Several PDFs made into one, or some pages taken out of one. Both are the same list: the PDFs in their order, and
// which pages of each are wanted.
export function PdfToolsPage() {
  const [items, setItems] = useState([]);
  const [each, setEach] = useState(false);
  const [name, setName] = useState("");
  const [folder, setFolder] = useState(null);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(0);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  const picker = useRef(null);
  const fresh = () => { setDone(""); setError(""); };
  const change = (key, values) => { fresh(); setItems((all) => all.map((item) => (item.key === key ? { ...item, ...values } : item))); };
  const move = (index, by) => {
    fresh();
    setItems((all) => {
      const next = [...all];
      [next[index], next[index + by]] = [next[index + by], next[index]];
      return next;
    });
  };
  const read = ({ key, file }, password = "") => countPages(file, password).then(
    (count) => change(key, { state: "ready", note: "", count, password, text: writePages(Array.from({ length: count }, (_, n) => n + 1)) }),
    (err) => change(key, { state: err.locked ? "locked" : "bad", note: err.message }));
  const add = (files) => {
    fresh();
    const rows = files.map((file) => ({ key: crypto.randomUUID(), file, name: file.name.replace(/\.pdf$/i, ""), state: "reading", note: "Reading it…", password: "", count: 0, text: "",
      open: !items.length && files.length === 1 }));
    setItems((all) => [...all, ...rows]);
    rows.forEach((row) => void read(row));
  };

  const rows = items.map((item) => ({ ...item, ...(item.state === "ready" ? readPages(item.text, item.count) : { pages: [], error: "" }) }));
  const wanted = rows.filter(({ pages }) => pages.length);
  const total = wanted.reduce((sum, { pages }) => sum + pages.length, 0);
  const waiting = rows.some((item) => item.state !== "ready" || item.error);
  const part = wanted.length === 1 && total < wanted[0].count;
  const suggested = !wanted.length ? "" : wanted.length > 1 ? `${wanted[0].name} joined`
    : part ? `${wanted[0].name} ${total === 1 ? "page" : "pages"} ${writePages(wanted[0].pages)}` : wanted[0].name;

  const browse = async () => {
    try { setFolder(await window.showDirectoryPicker({ id: "pdfs", mode: "readwrite", startIn: "documents" })); } catch (err) {
      if (err.name !== "AbortError") setError("That folder cannot be used. Choose another one.");
    }
  };
  const save = async () => {
    fresh();
    setMade(0);
    setBusy(true);
    try {
      const title = name.trim() || suggested;
      const files = await makePdfs(wanted, { each, title, onPage: setMade });
      let called = "";
      for (const { part: from, page, blob } of files) {
        called = await saveBlob(folder, `${safeName(each ? `${wanted[from].name} page ${page}` : title)}.pdf`, blob);
        if (!folder && files.length > 1) await wait(250); // a browser drops downloads that come all at once
      }
      const where = folder ? `in “${folder.name}”` : "in your browser's Downloads";
      setDone(each ? `${plural(files.length, "PDF")} saved ${where}, one for each page.` : `Saved ${where} as “${called}” (${plural(total, "page")}).`);
    } catch (err) {
      setError(`It did not work: ${err.message}`);
    } finally { setBusy(false); }
  };

  return (
    <section className="mediaPage">
      <span className="eyebrow">Services</span>
      <h1>PDF tools</h1>
      <section className="formCard" aria-label="PDFs">
        <h2>Join PDFs, or take out pages</h2>
        <p>Choose several PDFs to make them one document. Choose one PDF to take out only the pages needed. It is done here on the computer: nothing is uploaded, and the customer&apos;s own files are not changed.</p>
        <input ref={picker} type="file" hidden multiple accept="application/pdf,.pdf" aria-label="Choose PDFs" onChange={(event) => { add([...event.target.files]); event.target.value = ""; }} />
        <div className="actionRow">
          <button type="button" className={items.length ? "secondary" : undefined} disabled={busy} onClick={() => picker.current.click()}>{items.length ? "Add another PDF" : "Choose PDFs"}</button>
          {items.length > 0 && <button type="button" className="secondary" disabled={busy} onClick={() => { fresh(); setItems([]); setName(""); setEach(false); }}>Clear for the next customer</button>}
        </div>
        {items.length > 0 && <>
          <ol className="pdfFiles">{rows.map((item, index) => {
            const toggle = (page) => change(item.key, { text: writePages(item.pages.includes(page) ? item.pages.filter((one) => one !== page) : [...item.pages, page]) });
            return (
              <li key={item.key} className={item.state}>
                <div className="pdfFile">
                  <b>{item.name}{item.count > 0 && <small> {plural(item.count, "page")}</small>}</b>
                  <div className="mediaMoves">
                    {items.length > 1 && <>
                      <button type="button" className="secondary" aria-label={`Move ${item.name} up`} disabled={busy || !index} onClick={() => move(index, -1)}><ArrowUp size={16} /></button>
                      <button type="button" className="secondary" aria-label={`Move ${item.name} down`} disabled={busy || index === items.length - 1} onClick={() => move(index, 1)}><ArrowDown size={16} /></button>
                    </>}
                    <button type="button" className="secondary" aria-label={`Remove ${item.name}`} disabled={busy} onClick={() => { fresh(); setItems((all) => all.filter(({ key }) => key !== item.key)); }}><X size={16} /></button>
                  </div>
                </div>
                {item.note && <p className="mediaNote" role="status">{item.note}</p>}
                {item.state === "locked" && <Locked item={item} onOpen={(password) => void read(item, password)} />}
                {item.state === "ready" && item.count > 1 && <>
                  <div className="pdfChoose">
                    <label>Pages to take<input value={item.text} disabled={busy} autoComplete="off" placeholder="e.g. 1-3, 5" aria-invalid={Boolean(item.error)} onChange={(event) => change(item.key, { text: event.target.value })} /></label>
                    <button type="button" className="secondary" disabled={busy} onClick={() => change(item.key, { text: `1-${item.count}` })}>All</button>
                    <button type="button" className="secondary" disabled={busy} onClick={() => change(item.key, { text: "", open: true })}>None</button>
                  </div>
                  {item.error && <p className="mediaNote mediaProblems" role="alert">{item.error}</p>}
                  <details open={item.open} onToggle={(event) => { const { open } = event.currentTarget; if (open !== Boolean(item.open)) setItems((all) => all.map((one) => (one.key === item.key ? { ...one, open } : one))); }}>
                    <summary>Choose by looking at the pages</summary>
                    {item.open && <PdfPages file={item.file} password={item.password} count={item.count} chosen={item.pages} disabled={busy} onToggle={toggle} />}
                  </details>
                </>}
              </li>
            );
          })}</ol>
          <div className="mediaSave pdfSave">
            <FormField label="Save as"><select value={each ? "each" : "one"} disabled={busy} onChange={(event) => { fresh(); setEach(event.target.value === "each"); }}>
              <option value="one">One PDF</option><option value="each">A separate PDF for each page</option></select></FormField>
            {!each && <FormField label="Name"><input value={name} maxLength={140} placeholder={suggested} disabled={busy} autoComplete="off" onChange={(event) => { fresh(); setName(event.target.value); }} /></FormField>}
            {canChooseFolder() && <div><span>Save in</span> <button type="button" className="secondary" disabled={busy} onClick={() => void browse()}><FolderOpen size={16} /> {folder ? folder.name : "Downloads"}</button></div>}
          </div>
          <div className="actionRow"><button type="button" disabled={busy || waiting || !total} onClick={() => void save()}>
            {busy ? `Making it… ${made} of ${total}` : !total ? "Choose the pages" : each ? `Save ${plural(total, "PDF")}` : wanted.length > 1 ? `Join into one PDF (${plural(total, "page")})` : `Save ${plural(total, "page")} as a PDF`}</button></div>
          {!busy && waiting && <p className="muted">{rows.some(({ state }) => state === "reading") ? "Reading the PDFs…" : "Sort out the PDF marked above, or remove it, to continue."}</p>}
        </>}
        <FormSuccess message={done} />
        <FormError title="The PDF was not made." message={error} />
      </section>
    </section>
  );
}
