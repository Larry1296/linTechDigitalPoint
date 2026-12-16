// Names, numbers and saving for the songs and videos downloaded at the cyber desk.
import { apiBlob } from "../../core/api/client";

const tidy = (text) => String(text || "").replace(/[<>:"/\\|?*\u0000-\u001f]/g, " ").replace(/\s+/g, " ").trim(); // eslint-disable-line no-control-regex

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

// Brings a finished file from the server piece by piece into the chosen folder, or into the browser's own Downloads
// where a folder cannot be chosen (phones, Firefox, Safari). Returns the name it was saved under.
export async function saveFile({ path, size, name, folder, signal, onProgress }) {
  const pieces = async (write) => {
    for (let at = 0; at < size;) {
      const piece = await apiBlob(`${path}?from=${at}`, signal);
      if (!piece.size) throw new Error("The file stopped halfway. Try it again.");
      await write(piece);
      at += piece.size;
      onProgress?.(Math.round((100 * at) / size));
    }
  };
  if (!folder) {
    const all = [];
    await pieces(async (piece) => { all.push(piece); });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(all));
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    return name;
  }
  const free = await freeName(folder, name);
  const out = await (await folder.getFileHandle(free, { create: true })).createWritable();
  try {
    await pieces((piece) => out.write(piece));
    await out.close();
  } catch (err) {
    await out.abort().catch(() => {});
    await folder.removeEntry(free).catch(() => {});
    throw err;
  }
  return free;
}
