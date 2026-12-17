import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { FormField } from "../../components/forms/FormField";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { canChooseFolder, safeName, saveBlob } from "./mediaFiles";
import { mp3Size, QUALITIES, recordingLength, toMp3 } from "./recordingMp3";

const minutes = (seconds) => (seconds < 60 ? "under a minute" : seconds < 3600 ? `${Math.round(seconds / 60)} min` : `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`);

// Recordings already on this computer, made into MP3s here in the browser, to share on WhatsApp.
export function RecordingToMp3() {
  const [items, setItems] = useState([]);
  const [artist, setArtist] = useState("");
  const [chosen, setChosen] = useState("small");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  const picker = useRef(null);
  const stop = useRef(null);
  const quality = QUALITIES.find(({ id }) => id === chosen);
  const change = (key, values) => setItems((all) => all.map((item) => (item.key === key ? { ...item, ...values } : item)));
  useEffect(() => () => stop.current?.abort(), []);
  useEffect(() => {
    if (!busy) return undefined;
    const ask = (event) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [busy]);

  const add = (files) => {
    setDone("");
    setError("");
    const rows = files.map((file) => ({ key: crypto.randomUUID(), file, name: file.name.replace(/\.[^.]+$/, ""), seconds: 0, state: "reading", note: "Reading it…", percent: 0 }));
    setItems((all) => [...all, ...rows]);
    rows.forEach(({ key, file }) => void recordingLength(file).then(
      (seconds) => change(key, { seconds, state: "", note: "" }), (err) => change(key, { state: "bad", note: err.message })));
  };

  const left = items.filter((item) => item.state === "" || item.state === "failed");
  const make = async () => {
    setDone("");
    setError("");
    let folder = null;
    if (canChooseFolder()) {
      // Asked first, so the person can walk away while it works.
      try { folder = await window.showDirectoryPicker({ id: "recordings", mode: "readwrite", startIn: "music" }); } catch (err) {
        if (err.name !== "AbortError") setError("That folder cannot be used. Choose another one.");
        return;
      }
    }
    stop.current = new AbortController();
    const { signal } = stop.current;
    setBusy(true);
    let saved = 0;
    for (const { key, file, name } of left) {
      if (signal.aborted) break;
      change(key, { state: "working", note: "Making the MP3", percent: 0 });
      try {
        const title = name.trim() || "Recording";
        const mp3 = await toMp3(file, { title, artist: artist.trim(), quality, signal, onProgress: (percent) => change(key, { percent }) });
        const called = await saveBlob(folder, `${safeName(title)}.mp3`, mp3);
        saved += 1;
        change(key, { state: "done", percent: 100, note: `Saved as “${called}” (${Math.max(1, Math.round(mp3.size / 1e6))} MB)` });
      } catch (err) {
        change(key, err.name === "AbortError" ? { state: "", note: "Stopped", percent: 0 } : { state: "failed", note: `It did not work: ${err.message}`, percent: 0 });
      }
    }
    setBusy(false);
    if (saved) setDone(`${saved} ${saved === 1 ? "MP3" : "MP3s"} saved ${folder ? `in “${folder.name}”` : "in your browser's Downloads"}. In WhatsApp, attach it as a Document: it keeps its name and arrives as an MP3.`);
  };

  return (
    <section className="formCard" aria-label="Recording to MP3">
      <h2>Recording to MP3</h2>
      <p>Turn a recording on this computer, such as a church service from PRISM (MP4), into an MP3 to share. It is done here on the computer: nothing is uploaded.</p>
      <input ref={picker} type="file" hidden multiple accept="video/*,audio/*,.mkv,.mov,.ts" aria-label="Recordings" onChange={(event) => { add([...event.target.files]); event.target.value = ""; }} />
      <div className="actionRow"><button type="button" className={items.length ? "secondary" : undefined} disabled={busy} onClick={() => picker.current.click()}>{items.length ? "Add another" : "Choose recording"}</button></div>
      {items.length > 0 && <>
        <ul className="mediaRecordings">{items.map((item) => (
          <li key={item.key} className={item.state}>
            <div>
              <label>Name of the MP3<input value={item.name} maxLength={140} disabled={busy} onChange={(event) => change(item.key, { name: event.target.value })} /></label>
              <button type="button" className="secondary" aria-label={`Remove ${item.name}`} disabled={busy} onClick={() => setItems((all) => all.filter(({ key }) => key !== item.key))}><X size={16} /></button>
            </div>
            <small className="mediaName">{item.file.name}{item.seconds > 0 && ` · ${minutes(item.seconds)} · MP3 about ${mp3Size(item.seconds, quality)} MB`}</small>
            {item.note && <p className="mediaNote" role="status">{item.note}</p>}
            {item.state === "working" && <div className="mediaTotal"><div><b>{item.percent}%</b></div><progress max="100" value={item.percent} aria-label={`${item.name} made`}>{item.percent}%</progress></div>}
          </li>))}</ul>
        <div className="mediaSave">
          <FormField label="Sound"><select value={chosen} disabled={busy} onChange={(event) => setChosen(event.target.value)}>{QUALITIES.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}</select></FormField>
          <FormField label="Church or speaker (optional)" value={artist} maxLength={120} disabled={busy} autoComplete="off" onChange={(event) => setArtist(event.target.value)} />
        </div>
        <div className="actionRow">
          <button type="button" disabled={busy || !left.length} onClick={() => void make()}>{busy ? "Making the MP3…" : "Make MP3"}</button>
          {busy && <button type="button" className="secondary" onClick={() => stop.current?.abort()}>Stop</button>}
        </div>
        {busy && <p className="muted">Keep this page open until it is done.</p>}
      </>}
      <FormSuccess message={done} />
      <FormError title="Not everything worked." message={error} />
    </section>
  );
}
