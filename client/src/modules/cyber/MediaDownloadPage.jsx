import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, FolderOpen, X } from "lucide-react";
import { apiUrl } from "../../core/api/client";
import { FormField } from "../../components/forms/FormField";
import { FormError, FormSuccess } from "../../components/forms/FormNotice";
import { canChooseFolder, COMPUTER, computerReady, fileNames, filesOf, isPhone, keepAlone, keptAlone, NEWEST, partDone, readTracks, rememberComputer, safeName, saveFile, SERVER, shareComputer, sharing, stopSharing, totalDone, usesComputer } from "./mediaFiles";
import { RecordingToMp3 } from "./RecordingToMp3";
import "./media.css";

const FORMATS = [["mp3", "MP3 (music, 320 kbps)"], ["mp4", "MP4 (video, up to 1080p)"]];
const clock = (seconds) => {
  const s = Math.round(Number(seconds) || 0);
  const h = Math.floor(s / 3600);
  return `${h ? `${h}:` : ""}${String(Math.floor((s % 3600) / 60)).padStart(h ? 2 : 1, "0")}:${String(s % 60).padStart(2, "0")}`;
};
const wait = (ms, signal) => new Promise((resolve, reject) => {
  const stop = () => { clearTimeout(timer); reject(new DOMException("Stopped", "AbortError")); };
  const timer = setTimeout(() => { signal.removeEventListener("abort", stop); resolve(); }, ms);
  if (signal.aborted) stop(); else signal.addEventListener("abort", stop, { once: true });
});
const remove = (source, id) => source.send(`${id}/`, { method: "DELETE" }).catch(() => {});

// Starts a job on the server and follows it to its end. A job that is stopped or fails is deleted there.
async function run(source, path, body, signal, onStatus) {
  const started = await source.send(path, { method: "POST", body: JSON.stringify(body) });
  let missed = 0;
  try {
    for (;;) {
      await wait(source.own ? 600 : 1500, signal);
      let now;
      try {
        now = await source.send(`${started.id}/`, { signal });
        missed = 0;
      } catch (err) {
        // The internet dropping for a moment does not end it: the server carries on meanwhile.
        if (err.name === "AbortError" || (err.status && err.status < 500) || (missed += 1) > 20) throw err;
        continue;
      }
      onStatus(now);
      if (now.state === "failed") throw new Error(now.error);
      if (now.state === "done") return { ...now, id: started.id, wrong: started.wrong };
    }
  } catch (err) {
    void remove(source, started.id);
    throw err;
  }
}

const LOOK_AGAIN = 3000;
const LATE = 7; // times not found before saying more than "connecting": the computer may only just have started

// Downloading through this computer's own internet line: a small program, set up once. Where it was set up before, the
// page waits for it and connects by itself, and never asks for the setup again as if it was new.
function ThisComputer({ on, old, refused, disabled, shared, alone, onShare, onUse, onStop }) {
  const [trying, setTrying] = useState(false);
  const [missing, setMissing] = useState(false);
  const [tries, setTries] = useState(0);
  const known = !on && usesComputer();
  const waiting = !on && !disabled && (known || missing);
  const connect = useRef(onUse);
  useEffect(() => { connect.current = onUse; });
  useEffect(() => {
    if (!waiting) return undefined;
    let live = true;
    let timer;
    const look = async () => {
      const ready = await computerReady();
      if (!live) return;
      if (ready) { setMissing(false); setTries(0); connect.current(ready); return; }
      setTries((n) => n + 1);
      timer = setTimeout(look, LOOK_AGAIN);
    };
    void look();
    return () => { live = false; clearTimeout(timer); };
  }, [waiting]);
  const program = new URL(apiUrl("/api/programs/dukaflow-downloads.py"), window.location.href).href;
  const command = `python3 -m venv ~/.dukaflow && ~/.dukaflow/bin/pip install -U "yt-dlp[default]" deno imageio-ffmpeg && curl -fsSL ${program} -o ~/.dukaflow/dukaflow-downloads.py && ~/.dukaflow/bin/python ~/.dukaflow/dukaflow-downloads.py --always`;
  const use = async () => {
    setTrying(true);
    const ready = await computerReady();
    setTrying(false);
    setMissing(!ready);
    if (ready) onUse(ready);
  };
  if (on) return <>{old && <section className="formCard" aria-label="Newer program">
    <h2>A newer version is ready</h2>
    <p>With it, phones and all your other devices download through this computer by themselves, with nothing to set up on them. Run this once more in the terminal of this computer, then refresh this page. Until then only this computer downloads this way.</p>
    <pre className="mediaCommand">{command}</pre>
    <div className="actionRow"><button type="button" className="secondary" onClick={() => void navigator.clipboard?.writeText(command)}>Copy</button></div>
  </section>}<p className="formNotice formNoticeSuccess mediaWhere" role="status">Downloading through this computer&apos;s own internet line. <button type="button" className="secondary" disabled={disabled} onClick={onStop}>Use the server instead</button></p>
    {!old && shared?.may_link && <p className="muted mediaWhere">{alone ? "Phones and other devices do not download through this computer." : "Phones and other devices download through this computer too, by themselves, while it is on."}{" "}
      <button type="button" className="secondary" disabled={disabled} onClick={onShare}>{alone ? "Let them" : "Stop that"}</button></p>}</>;
  const setup = <>
    <pre className="mediaCommand">{command}</pre>
    <div className="actionRow"><button type="button" className="secondary" onClick={() => void navigator.clipboard?.writeText(command)}>Copy</button></div>
  </>;
  if (known) return (
    <section className="formCard" aria-label="Use this computer">
      <h2>Connecting to this computer</h2>
      <p role="status">{tries < LATE ? "The downloads program is already set up here. Waiting for it to start…"
        : "The downloads program is set up here but has not started. On Windows, open the Linux (WSL) terminal once; this page then connects by itself."}</p>
      {tries >= LATE && <details><summary>It still does not connect</summary>
        <p>Run this in the terminal of this computer. It repairs the program and makes it start with the computer.</p>{setup}</details>}
      <div className="actionRow"><button type="button" className="secondary" disabled={disabled} onClick={onStop}>Use the server instead</button></div>
    </section>
  );
  if (shared?.online && !missing) return <p className="formNotice formNoticeSuccess mediaWhere" role="status">Ready. Downloads go through your DukaFlow computer, so there is nothing to set up on this device.</p>;
  if (isPhone()) return (
    <section className="formCard" aria-label="Your downloads computer">
      <h2>{refused ? "YouTube refused our server" : "Download through a computer"}</h2>
      {shared?.computers.length ? <p role="status">The computer that downloads for you is off or has no internet. Turn it on, and this page works by itself.</p>
        : shared?.may_link ? <p>YouTube often refuses servers, but not an ordinary internet line. On a computer, open this same page and press “Use this computer”. It is done once: from then on this phone and all your other devices download through it by themselves, while it is on.</p>
          : <p>YouTube often refuses servers, but not an ordinary internet line. Ask the owner or administrator to open this page on a computer and press “Use this computer”, once. After that this phone downloads by itself.</p>}
    </section>
  );
  return (
    <section className="formCard" aria-label="Use this computer">
      <h2>{refused ? "YouTube refused our server" : "Download through this computer"}</h2>
      <p>YouTube often refuses servers, but not your own internet line. A small program on this computer does the downloading there with yt-dlp; this page works the same.{shared?.may_link && " Phones and your other devices then download through it too, by themselves."}</p>
      <div className="actionRow"><button type="button" disabled={disabled || trying} onClick={() => void use()}>{trying ? "Looking for it…" : "Use this computer"}</button></div>
      {missing && <>
        <p><b>The program is not running here yet.</b> Copy this into the terminal of this computer, once (Linux or WSL). It is done only once on each computer: from then on it starts by itself whenever the computer does. If the browser asks to reach apps on this device, allow it.</p>
        {setup}
        <p className="muted">This page connects by itself as soon as the program runs.</p>
      </>}
    </section>
  );
}

const row = (song, format) => ({ key: crypto.randomUUID(), video: song.video, title: song.title, artist: song.artist, duration: song.duration,
  mixtape: song.mixtape, tracks: song.tracks || [], split: false, format, state: "", note: "" });

// The songs of a playlist or a mixtape, to tick the ones wanted.
function ChooseSongs({ songs, onChosen, onBack }) {
  const [ticked, setTicked] = useState(() => new Set());
  const [search, setSearch] = useState("");
  const words = search.trim().toLowerCase();
  const shown = songs.map((song, n) => ({ song, n })).filter(({ song }) => `${song.title} ${song.artist}`.toLowerCase().includes(words));
  const all = shown.length > 0 && shown.every(({ n }) => ticked.has(n));
  const tick = (numbers, on) => setTicked((now) => {
    const next = new Set(now);
    numbers.forEach((n) => (on ? next.add(n) : next.delete(n)));
    return next;
  });
  return (
    <div className="mediaChoose">
      {songs.length > 10 && <FormField label="Find a song" type="search" value={search} autoComplete="off" onChange={(event) => setSearch(event.target.value)} />}
      <label className="mediaCheck"><input type="checkbox" checked={all} onChange={() => tick(shown.map(({ n }) => n), !all)} /> <b>{words ? `All ${shown.length} found` : `All ${songs.length} songs`}</b></label>
      <ul>{shown.map(({ song, n }) => (
        <li key={n}><label className="mediaCheck"><input type="checkbox" checked={ticked.has(n)} onChange={() => tick([n], !ticked.has(n))} />
          <span>{n + 1}. {song.title}{song.artist && <small> · {song.artist}</small>}{" "}<small>{clock(song.duration ?? song.end - song.start)}</small></span></label></li>))}</ul>
      <div className="actionRow">
        <button type="button" disabled={!ticked.size} onClick={() => onChosen(songs.filter((_, n) => ticked.has(n)))}>{ticked.size ? `Add the ${ticked.size} chosen` : "Tick the songs you want"}</button>
        <button type="button" className="secondary" onClick={onBack}>Back</button>
      </div>
    </div>
  );
}

// A mixtape or a playlist: whether it is wanted whole or song by song.
function Question({ found, onAnswer }) {
  const [list, setList] = useState("");
  const [times, setTimes] = useState("");
  const [choosing, setChoosing] = useState(false);
  const { item } = found;
  const songs = item.list?.songs || [];
  const typed = readTracks(times, item.duration);
  if (item.list && (list === "" || !item.video)) {
    return (
      <section className="formCard mediaAsk" aria-label={item.list.title || "Playlist"}>
        <h2>{item.list.title || "Playlist"}</h2>
        <p>This link is a list of {songs.length} songs. Which do you want?</p>
        {choosing ? <ChooseSongs songs={songs} onBack={() => setChoosing(false)} onChosen={(some) => onAnswer(some.map((song) => ({ song })))} /> : <div className="actionRow">
          <button type="button" onClick={() => onAnswer(songs.map((song) => ({ song })))}>All {songs.length} songs</button>
          <button type="button" onClick={() => setChoosing(true)}>Choose songs</button>
          {item.video && <button type="button" className="secondary" onClick={() => (item.mixtape ? setList("one") : onAnswer([{ song: item }]))}>Only “{item.title}”</button>}
          <button type="button" className="secondary" onClick={() => onAnswer([])}>None of it</button>
        </div>}
      </section>
    );
  }
  return (
    <section className="formCard mediaAsk" aria-label={item.title}>
      <h2>{item.title}</h2>
      <p>This is a mixtape ({clock(item.duration)}){item.tracks.length ? ` of ${item.tracks.length} songs` : ""}. How do you want it?</p>
      {choosing ? <ChooseSongs songs={item.tracks} onBack={() => setChoosing(false)} onChosen={(tracks) => onAnswer([{ song: item, tracks }])} /> : <div className="actionRow">
        <button type="button" onClick={() => onAnswer([{ song: item }])}>The whole mixtape as one file</button>
        {item.tracks.length > 0 && <button type="button" onClick={() => onAnswer([{ song: item, tracks: item.tracks }])}>Each of the {item.tracks.length} songs, separately</button>}
        {item.tracks.length > 0 && <button type="button" onClick={() => setChoosing(true)}>Choose songs</button>}
        <button type="button" className="secondary" onClick={() => onAnswer([])}>Leave it out</button>
      </div>}
      {!item.tracks.length && <>
        <p className="muted">YouTube lists no songs for this one, so it cannot be split by itself. If you have the song times (often in the comments), paste them here.</p>
        <label className="mediaTimes">Song times<textarea rows={4} value={times} onChange={(event) => setTimes(event.target.value)} placeholder={"0:00 Artist - Song\n3:45 Artist - Song"} /></label>
        {typed.length > 1 && <button type="button" onClick={() => onAnswer([{ song: item, tracks: typed }])}>Split it into these {typed.length} songs</button>}
      </>}
    </section>
  );
}

export function MediaDownloadPage() {
  const [links, setLinks] = useState("");
  const [format, setFormat] = useState("mp3");
  const [looking, setLooking] = useState(null);
  const [asks, setAsks] = useState([]);
  const [items, setItems] = useState([]);
  const [numbered, setNumbered] = useState(true);
  const [from, setFrom] = useState("1");
  const [folder, setFolder] = useState(null);
  const [inside, setInside] = useState("");
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState([]);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [version, setVersion] = useState(0); // of the program on this computer; 0 while the server is used
  const own = version > 0;
  const [refused, setRefused] = useState(false);
  const [shared, setShared] = useState(null); // whether a computer downloads for all the business's devices
  const [alone, setAlone] = useState(keptAlone);
  const through = !own && Boolean(shared?.online);
  const source = own ? COMPUTER : SERVER;
  const stop = useRef(null);
  const working = busy || Boolean(looking);
  const choose = (now) => { rememberComputer(now > 0); setVersion(now); setRefused(false); setProblems([]); setError(""); };
  // A computer turned on later is noticed by itself. Not known (no internet just now): the page works as without one.
  useEffect(() => {
    let live = true;
    const look = () => sharing().then((now) => { if (live && now?.computers) setShared(now); }, () => {});
    void look();
    const timer = own ? undefined : setInterval(look, 15000);
    return () => { live = false; clearInterval(timer); };
  }, [own]);
  // The administrator's computer, once its program runs, is offered to every other device without being asked.
  const share = version >= NEWEST && !alone && shared?.may_link;
  useEffect(() => {
    if (share) shareComputer(shared).catch(() => {}); // tried again the next time the page is opened
  }, [share]);
  const changeSharing = async () => {
    try {
      if (!alone) await stopSharing();
      setShared(await sharing());
      keepAlone(!alone);
      setAlone(!alone);
    } catch (err) { setError(err.message); }
  };
  // Leaving the page stops what is running; the browser asks first when the tab is being closed.
  useEffect(() => () => stop.current?.abort(), []);
  useEffect(() => {
    if (!working) return undefined;
    const ask = (event) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [working]);

  const files = filesOf(items);
  const names = fileNames(files, { numbered, from: Math.max(Number.parseInt(from, 10) || 1, 0) });
  const change = (key, values) => setItems((all) => all.map((item) => (item.key === key ? { ...item, ...(typeof values === "function" ? values(item) : values) } : item)));
  const move = (index, by) => setItems((all) => {
    const next = [...all];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    return next;
  });

  const look = async () => {
    stop.current = new AbortController();
    setLooking({ step: "Checking the links", percent: 0 });
    setError("");
    setDone("");
    setProblems([]);
    try {
      const found = await run(source, "look/", { links }, stop.current.signal, setLooking);
      void remove(source, found.id);
      // Every link keeps its place in what was pasted, also one that is asked about first.
      const base = Date.now();
      const good = found.items.map((item, n) => ({ ...item, at: base + n })).filter((item) => !item.error);
      const ready = good.filter((item) => !item.list && !item.mixtape);
      setItems((all) => [...all, ...ready.map((song) => ({ ...row(song, format), at: song.at }))]);
      setAsks((all) => [...all, ...good.filter((item) => item.list || item.mixtape).map((item) => ({ key: crypto.randomUUID(), item, format }))]);
      setProblems([...(found.wrong || []).map((link) => `${link}: not a YouTube link.`), ...found.items.filter((item) => item.error).map((item) => `${item.link}: ${item.error}`)]);
      const turnedAway = !own && !through && found.items.some((item) => /YouTube is refusing/.test(item.error));
      setRefused(turnedAway);
      if (!turnedAway) setLinks("");
    } catch (err) {
      if (err.name !== "AbortError") setError(err.message);
      if (own && !(await computerReady())) setVersion(0); // it stopped: the page waits for it again
    } finally {
      setLooking(null);
    }
  };

  const answer = (found, chosen) => {
    setAsks((all) => all.filter((ask) => ask.key !== found.key));
    const { at } = found.item;
    const added = chosen.map(({ song, tracks }) => ({ ...row(song, found.format), at, ...(tracks ? { split: true, tracks } : {}) }));
    setItems((all) => {
      const next = all.findIndex((item) => item.at > at);
      return next < 0 ? [...all, ...added] : [...all.slice(0, next), ...added, ...all.slice(next)];
    });
    // A mixtape's songs belong together: a folder of their own is suggested, named after it.
    if (chosen.length === 1 && chosen[0].tracks && !inside) setInside(safeName(chosen[0].song.title));
  };

  const browse = async () => {
    try {
      const chosen = await window.showDirectoryPicker({ id: "media", mode: "readwrite", startIn: "music" });
      setFolder(chosen);
      return chosen;
    } catch (err) {
      if (err.name !== "AbortError") setError("That folder cannot be used. Choose another one.");
      return null;
    }
  };

  const download = async () => {
    setError("");
    setDone("");
    let place = folder;
    if (canChooseFolder() && !place && !(place = await browse())) return;
    stop.current = new AbortController();
    const { signal } = stop.current;
    setBusy(true);
    let saved = 0;
    let failed = 0;
    try {
      if (place) {
        if (await place.requestPermission?.({ mode: "readwrite" }) === "denied") throw new Error("The browser was not allowed to save in that folder. Choose it again.");
        if (inside.trim()) place = await place.getDirectoryHandle(safeName(inside), { create: true });
      }
      let turnedAway = false;
      const one = async (item) => {
        const called = files.flatMap((file, n) => (file.item === item.key ? [names[n]] : []));
        // It only ever goes forward: a video comes as picture then sound, each counted from zero by YouTube.
        const tell = (note, part = 0) => change(item.key, (now) => ({ state: "working", note, progress: Math.max(now.progress || 0, part) }));
        try {
          change(item.key, { state: "working", note: "Starting", progress: 0 });
          const { video, title, artist } = item;
          const tracks = item.split ? item.tracks.map(({ title: t, artist: a, start, end }) => ({ title: t || "Untitled", artist: a, start, end })) : [];
          const job = await run(source, "fetch/", { video, format: item.format, title: title || "Untitled", artist, tracks }, signal,
            (now) => tell(now.state === "waiting" ? "Waiting for its turn" : `${now.step || "Nearly done"} ${now.percent ? `${now.percent}%` : ""}`, partDone(now)));
          try {
            for (const [n, file] of job.files.entries()) {
              await saveFile({ source, path: `${job.id}/files/${n}/`, size: file.size, name: called[n], folder: place, signal,
                onProgress: (percent) => tell(`Saving ${job.files.length > 1 ? `${n + 1} of ${job.files.length} ` : ""}${percent}%`, 0.9 + (0.1 * (n + percent / 100)) / job.files.length) });
              saved += 1;
            }
          } finally { void remove(source, job.id); }
          change(item.key, { state: "done", note: "Saved" });
        } catch (err) {
          if (signal.aborted) { change(item.key, { state: "", note: "Stopped", progress: 0 }); return; }
          failed += 1;
          if (!own && !through && /YouTube is refusing/.test(err.message)) { turnedAway = true; setRefused(true); }
          change(item.key, { state: "failed", note: err.message, progress: 0 });
        }
      };
      // On this computer three run together: while one is made into an MP3, the next already comes in. The order and the
      // numbers were settled before, so it does not matter which is finished first. On the server, one after another.
      const waiting = items.filter((item) => item.state !== "done");
      await Promise.all(Array.from({ length: own ? 3 : 1 }, async () => {
        while (waiting.length && !signal.aborted && !turnedAway) await one(waiting.shift());
      }));
      const where = place ? `in “${place.name}”` : "in your browser's Downloads";
      if (saved) setDone(`${saved} ${saved === 1 ? "file" : "files"} saved ${where}.`);
      if (failed) setError(`${failed} could not be downloaded. The reason is beside each one; press Download to try ${failed === 1 ? "it" : "them"} again.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const left = items.filter((item) => item.state !== "done").length;
  const total = totalDone(items);
  return (
    <section className="mediaPage">
      <span className="eyebrow">Services</span>
      <h1>Music &amp; video downloads</h1>
      <section className="formCard" aria-label="Links">
        <label className="mediaTimes">YouTube links
          <textarea rows={4} value={links} disabled={working} onChange={(event) => setLinks(event.target.value)} placeholder="Paste one link, or many: one on each line. Songs, videos, mixtapes and playlists." />
        </label>
        <FormField label="Download as">
          <select value={format} disabled={working} onChange={(event) => setFormat(event.target.value)}>{FORMATS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>
        </FormField>
        <div className="actionRow">
          <button type="button" disabled={working || !links.trim()} onClick={() => void look()}>{looking ? `${looking.step || "Waiting for its turn"}…` : "Check links"}</button>
          {looking && <button type="button" className="secondary" onClick={() => stop.current?.abort()}>Stop</button>}
        </div>
        <p className="muted">Download only what is yours to copy, or what its owner allows.</p>
        {problems.length > 0 && <ul className="mediaProblems">{problems.map((text) => <li key={text}>{text}</li>)}</ul>}
      </section>

      <ThisComputer on={own} old={version < NEWEST} refused={refused} disabled={working} shared={shared} alone={alone} onShare={() => void changeSharing()} onUse={choose} onStop={() => choose(0)} />

      {asks.map((found) => <Question key={found.key} found={found} onAnswer={(chosen) => answer(found, chosen)} />)}

      {items.length > 0 && <section className="formCard" aria-label="To download">
        <h2>To download ({files.length} {files.length === 1 ? "file" : "files"})</h2>
        <ol className="mediaList">
          {items.map((item, index) => {
            const first = files.findIndex((file) => file.item === item.key);
            return (
              <li key={item.key} className={item.state}>
                <div className="mediaItem">
                  <label>{item.split ? "Mixtape" : "Title"}<input value={item.title} maxLength={200} disabled={busy} onChange={(event) => change(item.key, { title: event.target.value })} /></label>
                  <label>Artist<input value={item.artist} maxLength={200} disabled={busy} onChange={(event) => change(item.key, { artist: event.target.value })} /></label>
                  <label>Format<select value={item.format} disabled={busy} onChange={(event) => change(item.key, { format: event.target.value, state: "", note: "", progress: 0 })}>
                    {FORMATS.map(([id]) => <option key={id} value={id}>{id.toUpperCase()}</option>)}</select></label>
                  <div className="mediaMoves">
                    <button type="button" className="secondary" aria-label={`Move ${item.title} up`} disabled={busy || !index} onClick={() => move(index, -1)}><ArrowUp size={16} /></button>
                    <button type="button" className="secondary" aria-label={`Move ${item.title} down`} disabled={busy || index === items.length - 1} onClick={() => move(index, 1)}><ArrowDown size={16} /></button>
                    <button type="button" className="secondary" aria-label={`Remove ${item.title}`} disabled={busy} onClick={() => setItems((all) => all.filter((each) => each.key !== item.key))}><X size={16} /></button>
                  </div>
                </div>
                {item.split ? <details open={item.tracks.length <= 30}>
                  <summary>{item.tracks.length} songs, one file each</summary>
                  {item.format === "mp4" && <p className="muted">Video can only be cut where the picture refreshes, so a song may start a few seconds early.</p>}
                  <ul className="mediaTracks">{item.tracks.map((track, n) => (
                    <li key={track.start}>
                      <small>{clock(track.start)}</small>
                      <input aria-label={`Song ${n + 1} title`} value={track.title} maxLength={200} disabled={busy}
                        onChange={(event) => change(item.key, (now) => ({ tracks: now.tracks.map((t, i) => (i === n ? { ...t, title: event.target.value } : t)) }))} />
                      <input aria-label={`Song ${n + 1} artist`} value={track.artist} maxLength={200} disabled={busy} placeholder="Artist"
                        onChange={(event) => change(item.key, (now) => ({ tracks: now.tracks.map((t, i) => (i === n ? { ...t, artist: event.target.value } : t)) }))} />
                      <button type="button" className="secondary" aria-label={`Leave out ${track.title}`} disabled={busy || item.tracks.length === 1}
                        onClick={() => change(item.key, (now) => ({ tracks: now.tracks.filter((_, i) => i !== n) }))}><X size={14} /></button>
                      <small className="mediaName">{names[first + n]}</small>
                    </li>))}</ul>
                </details> : <small className="mediaName">{names[first]} · {clock(item.duration)}</small>}
                {item.note && <p className="mediaNote" role="status">{item.note}</p>}
              </li>
            );
          })}
        </ol>

        <div className="mediaSave">
          <label className="mediaCheck"><input type="checkbox" checked={numbered} disabled={busy} onChange={(event) => setNumbered(event.target.checked)} /> Number the files in this order</label>
          {numbered && <FormField label="Start at" type="number" min="0" step="1" value={from} disabled={busy} onChange={(event) => setFrom(event.target.value)} />}
          {canChooseFolder() ? <>
            <div><span>Save in</span> <button type="button" className="secondary" disabled={busy} onClick={() => void browse()}><FolderOpen size={16} /> {folder ? folder.name : "Browse…"}</button></div>
            <FormField label="New folder inside it (optional)" value={inside} maxLength={120} disabled={busy} autoComplete="off" placeholder="e.g. Gospel hits" onChange={(event) => setInside(event.target.value)} />
          </> : <p className="muted">This browser saves in its own Downloads folder. To choose the folder, open this page in Chrome or Edge on a computer.</p>}
        </div>
        <p className="muted"><b>For a flash drive:</b> most woofers, car radios and TVs only play from one formatted as FAT32, not NTFS or exFAT. To check on Windows, right-click the drive in This PC and choose Properties. Formatting erases the drive, so copy what is on it first.</p>
        <div className="actionRow">
          <button type="button" disabled={working || !left} onClick={() => void download()}>{busy ? "Downloading…" : left ? "Download" : "All saved"}</button>
          {busy ? <button type="button" className="secondary" onClick={() => stop.current?.abort()}>Stop</button>
            : <button type="button" className="secondary" onClick={() => { setItems([]); setInside(""); setDone(""); setError(""); }}>Clear the list</button>}
        </div>
        {(busy || total > 0) && <div className="mediaTotal">
          <div><b>{total}%</b> <span>{items.length - left} of {items.length} finished</span></div>
          <progress max="100" value={total} aria-label="Total downloaded">{total}%</progress>
        </div>}
        {busy && <p className="muted">Keep this page open until it is done.</p>}
      </section>}
      <FormSuccess message={done} />
      <FormError title="Not everything worked." message={error} />
      <RecordingToMp3 />
    </section>
  );
}
