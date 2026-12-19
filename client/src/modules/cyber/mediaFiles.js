// Names, numbers and saving for the songs and videos downloaded at the cyber desk.

// YouTube refuses servers but not a home or shop line, so each computer downloads for itself: the page talks to a small
// program on the computer it is open on (server/apps/cyber/media_worker.py), never to the server or another computer.
const OWN = "http://127.0.0.1:8717/";
const REMEMBER = "dukaflow.ownDownloads";

async function ask(path, options) {
  let answer;
  try {
    answer = await fetch(OWN + path, options);
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    throw new Error("The downloads program on this computer is not answering. This page connects to it again by itself as soon as it runs.", { cause: err });
  }
  if (!answer.ok) throw Object.assign(new Error((await answer.json().catch(() => ({}))).detail || "It did not work."), { status: answer.status });
  return answer;
}
export const COMPUTER = {
  send: async (path, options) => { const answer = await ask(path, options); return answer.status === 204 ? undefined : answer.json(); },
  piece: async (path, signal) => (await ask(path, { signal })).blob() };

export const usesComputer = () => { try { return localStorage.getItem(REMEMBER) === "1"; } catch { return false; } };
export function rememberComputer() {
  try { localStorage.setItem(REMEMBER, "1"); } catch { /* asked again next time */ }
}
export const NEWEST = 6; // VERSION in media_worker.py: an older program still works, but before 5 not with Facebook, and before 6 without MP4 sizes
// The program's version, or 0 when it is not running.
export const computerReady = () => ask("", {}).then((answer) => answer.json()).then((data) => data.version || 1, () => 0);

const tidy = (text) => String(text || "").replace(/[<>:"/\\|?*\u0000-\u001f]/g, " ").replace(/\s+/g, " ").trim(); // eslint-disable-line no-control-regex

// How far one song is, 0 to 1: most of the time goes to getting it from the site, then making the file, then saving it.
export function partDone({ state, step, percent }) {
  if (state === "done") return 0.9;
  const part = (Number(percent) || 0) / 100;
  return state !== "working" ? 0 : /^Getting/.test(step) ? part * 0.7 : /^(Cutting|Making|Finishing)/.test(step) ? 0.7 + part * 0.2 : 0;
}

const MP3_BYTES = 40000; // one second at 320 kbps
const long = (track) => Math.max(track.end - track.start, 0);

// Bytes of one song cut out of a mixtape: an MP3's follow from its length, a video's are its share of the whole. 0: not known.
export const trackSize = (item, track, whole = item.size) => (item.format === "mp3" ? long(track) * MP3_BYTES
  : item.duration ? ((whole || 0) * long(track)) / item.duration : 0);

// What was known before downloading. "size" is the video's as an MP4; the songs of a playlist come without it.
function expected(item, whole = item.size) {
  if (item.split) return item.tracks.reduce((sum, track) => sum + trackSize(item, track, whole), 0);
  return item.format === "mp3" ? (Number(item.duration) || 0) * MP3_BYTES : item.format === "mp4" ? whole || 0 : 0;
}

// Bytes of one item: its saved files, else what was expected, else what the site says while it comes in. 0: not known yet.
export const itemSize = (item) => item.saved || expected(item) || expected(item, item.heard);

// The list in bytes: all of it, what is downloaded so far, and how many items have no known size yet.
export function listSize(items) {
  return items.reduce((sum, item) => {
    const size = itemSize(item);
    return { all: sum.all + size, done: sum.done + size * (item.state === "done" ? 1 : item.progress || 0), unknown: sum.unknown + (size ? 0 : 1) };
  }, { all: 0, done: 0, unknown: 0 });
}

// "5.5 MB", "120 MB", "1.25 GB"
export function inMb(bytes) {
  const mb = bytes / 1e6;
  if (mb >= 1000) return `${Number((mb / 1000).toFixed(2))} GB`;
  return `${mb >= 100 ? Math.round(mb) : Number(mb.toFixed(1))} MB`;
}

// The whole list, 0 to 100: a big file counts for more than a small one, and 100 only once everything is saved. Where a
// size was not known from the start, length counts instead, so the bar does not jump when the size comes.
export function totalDone(items) {
  const sized = items.every((item) => expected(item) > 0);
  const size = (item) => (sized ? expected(item) : Math.max(Number(item.duration) || 0, 60));
  const all = items.reduce((sum, item) => sum + size(item), 0);
  return all ? Math.floor((100 * items.reduce((sum, item) => sum + size(item) * (item.state === "done" ? 1 : item.progress || 0), 0)) / all + 1e-6) : 0;
}

// A name every computer and phone accepts: no forbidden signs, not too long, no dot at its end.
export const safeName = (text) => tidy(text).slice(0, 140).replace(/[. ]+$/, "") || "Untitled";

// The files the list makes, in order: each song or video, and each song of a mixtape that is being split.
export function filesOf(items) {
  return items.flatMap((item) => (item.split ? item.tracks.map((track) => ({ ...track, item: item.key, format: item.format })) : [{ ...item, item: item.key }]));
}

// "1 Song title - Artist.mp3". With ten files or more the numbers are 01, 02 … so car radios and phones keep the order.
export function fileNames(files, { numbered, from = 1 }) {
  const width = String(from + files.length - 1).length;
  const used = new Set();
  return files.map((file, n) => {
    const name = safeName([tidy(file.title), tidy(file.artist)].filter(Boolean).join(" - "));
    const base = numbered ? `${String(from + n).padStart(width, "0")} ${name}` : name;
    let full = `${base}.${file.format}`;
    for (let again = 2; used.has(full.toLowerCase()); again += 1) full = `${base} (${again}).${file.format}`;
    used.add(full.toLowerCase());
    return full;
  });
}

// A track list typed or pasted as "0:00 Artist - Song" lines, for a mixtape whose video lists no songs.
export function readTracks(text, duration) {
  const rows = String(text || "").split("\n").flatMap((line) => {
    const time = line.match(/(?:(\d{1,2}):)?(\d{1,3}):(\d{2})/);
    if (!time) return [];
    const name = line.replace(time[0], " ").replace(/[[(]\s*[\])]/g, " ").replace(/^\s*\d{1,3}\s*[.):]\s+/, "").replace(/\s+/g, " ").replace(/^[\s\-–—|.]+|[\s\-–—|]+$/g, "");
    const [left, ...rest] = name.split(/\s+[-–—]\s+/);
    return [{ start: Number(time[1] || 0) * 3600 + Number(time[2]) * 60 + Number(time[3]), title: rest.length ? rest.join(" - ") : left, artist: rest.length ? left : "" }];
  }).sort((a, b) => a.start - b.start);
  return rows.map((row, n) => ({ ...row, title: row.title || `Song ${n + 1}`, end: rows[n + 1]?.start ?? duration })).filter((row) => row.end > row.start);
}

export const canChooseFolder = () => typeof window !== "undefined" && typeof window.showDirectoryPicker === "function";

async function exists(folder, name) {
  try { await folder.getFileHandle(name); return true; } catch (err) { return err?.name === "TypeMismatchError"; }
}

// A name not yet taken in the folder, so nothing already there is ever written over.
async function freeName(folder, name) {
  const dot = name.lastIndexOf(".");
  let free = name;
  for (let n = 2; await exists(folder, free); n += 1) free = `${name.slice(0, dot)} (${n})${name.slice(dot)}`;
  return free;
}

// Brings a finished file from the program piece by piece into the chosen folder, or into the browser's own Downloads
// where a folder cannot be chosen (phones, Firefox, Safari). Returns the name it was saved under.
export async function saveFile({ path, size, name, folder, signal, onProgress }) {
  const pieces = async (write) => {
    for (let at = 0; at < size;) {
      const piece = await COMPUTER.piece(`${path}?from=${at}`, signal);
      if (!piece.size) throw new Error("The file stopped halfway. Try it again.");
      await write(piece);
      at += piece.size;
      onProgress?.(Math.round((100 * at) / size));
    }
  };
  if (!folder) {
    const all = [];
    await pieces(async (piece) => { all.push(piece); });
    return offer(new Blob(all), name);
  }
  return writeInto(folder, name, (out) => pieces((piece) => out.write(piece)));
}

// Saves what is already whole, the same way.
export const saveBlob = async (folder, name, blob) => (folder ? writeInto(folder, name, (out) => out.write(blob)) : offer(blob, name));

function offer(blob, name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  return name;
}

async function writeInto(folder, name, write) {
  const free = await freeName(folder, name);
  const out = await (await folder.getFileHandle(free, { create: true })).createWritable();
  try {
    await write(out);
    await out.close();
  } catch (err) {
    await out.abort().catch(() => {});
    await folder.removeEntry(free).catch(() => {});
    throw err;
  }
  return free;
}
