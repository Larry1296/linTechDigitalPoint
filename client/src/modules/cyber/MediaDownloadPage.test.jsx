import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiBlob: vi.fn(), apiUrl: (path) => path }));
import { api, apiBlob } from "../../core/api/client";
import { fileNames, partDone, readTracks, totalDone } from "./mediaFiles";
import { MediaDownloadPage } from "./MediaDownloadPage";

const song = { link: "https://youtu.be/aaaaaaaaaaa", error: "", video: "aaaaaaaaaaa", title: "Vitu Ndogo", artist: "Otile", duration: 200, mixtape: false, tracks: [] };
const mix = { link: "https://youtu.be/bbbbbbbbbbb", error: "", video: "bbbbbbbbbbb", title: "Gospel Mix 2026", artist: "DJ Juma", duration: 3600, mixtape: true,
  tracks: [{ title: "First", artist: "Ann", start: 0, end: 200 }, { title: "Second", artist: "Ben", start: 200, end: 400 }] };
const SOON = { timeout: 8000 }; // the page asks the server every second and a half
let folder, written, found, shared;
const directory = (name, files = {}) => ({ name, files, requestPermission: async () => "granted", removeEntry: async () => {},
  getDirectoryHandle: async (inner) => directory(inner, files),
  getFileHandle: async (file, options) => {
    if (!options?.create && !(file in files)) throw new DOMException("none", "NotFoundError");
    return { createWritable: async () => ({ write: async () => { files[file] = (files[file] || 0) + 1; }, close: async () => { written.push(file); }, abort: async () => {} }) };
  } });

beforeEach(() => {
  written = [];
  folder = directory("Music");
  window.showDirectoryPicker = vi.fn(async () => folder);
  let last;
  shared = { online: false, computers: [], may_link: false };
  api.mockImplementation(async (path, options) => {
    if (path.endsWith("/computer/")) return options?.method === "POST" ? { id: "c1", key: "secret" } : shared;
    if (options?.method === "POST") { last = JSON.parse(options.body); return { id: "j1", wrong: [] }; }
    if (options?.method === "DELETE") return undefined;
    return last.links ? { state: "done", items: found, files: [] } : { state: "done", items: [], files: (last.tracks.length ? last.tracks : [1]).map(() => ({ size: 4 })) };
  });
  apiBlob.mockImplementation(async () => new Blob(["abcd"]));
});
afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); vi.unstubAllGlobals(); delete window.showDirectoryPicker; });

const check = async () => {
  render(<MediaDownloadPage />);
  fireEvent.change(screen.getByLabelText("YouTube links"), { target: { value: "https://youtu.be/aaaaaaaaaaa https://youtu.be/bbbbbbbbbbb" } });
  fireEvent.click(screen.getByRole("button", { name: "Check links" }));
};
const fetched = () => api.mock.calls.filter(([path]) => path.endsWith("/fetch/")).map(([, options]) => JSON.parse(options.body));

it("names files with their number, title and artist, safely and without repeats", () => {
  const files = [{ title: "A/B: C?", artist: "X", format: "mp3" }, { title: "Same", artist: "", format: "mp3" }, { title: "Same", artist: "", format: "mp3" }];
  expect(fileNames(files, { numbered: true })).toEqual(["1 A B C - X.mp3", "2 Same.mp3", "3 Same.mp3"]);
  expect(fileNames(files, { numbered: false }).slice(1)).toEqual(["Same.mp3", "Same (2).mp3"]);
  expect(fileNames(Array(10).fill(files[0]), { numbered: true })[0]).toBe("01 A B C - X.mp3");
});

it("reads song times pasted by hand", () => {
  expect(readTracks("1. 0:00 Ann - First\n[3:20] Ben - Second\nthanks for watching\n1:00:05 Third", 4000)).toEqual([
    { start: 0, end: 200, title: "First", artist: "Ann" }, { start: 200, end: 3605, title: "Second", artist: "Ben" }, { start: 3605, end: 4000, title: "Third", artist: "" }]);
});

it("asks how a mixtape is wanted, splits it, and saves every file numbered in a new folder", { timeout: 20000 }, async () => {
  found = [song, mix];
  await check();
  fireEvent.click(await screen.findByRole("button", { name: "Each of the 2 songs, separately" }, SOON));
  expect(screen.getByLabelText(/New folder inside it/)).toHaveValue("Gospel Mix 2026");
  expect(screen.getByText(/1 Vitu Ndogo - Otile\.mp3/)).toBeInTheDocument();
  // The mixtape moved to the top takes the first numbers.
  fireEvent.click(screen.getByRole("button", { name: "Move Gospel Mix 2026 up" }));
  fireEvent.click(screen.getByRole("button", { name: "Download" }));
  expect(await screen.findByText("3 files saved in “Gospel Mix 2026”.", {}, SOON)).toBeInTheDocument();
  expect(screen.getByRole("progressbar", { name: "Total downloaded" })).toHaveValue(100);
  expect(screen.getByText("2 of 2 finished")).toBeInTheDocument();
  expect(written).toEqual(["1 First - Ann.mp3", "2 Second - Ben.mp3", "3 Vitu Ndogo - Otile.mp3"]);
  expect(fetched().map((job) => [job.video, job.format, job.tracks.length])).toEqual([["bbbbbbbbbbb", "mp3", 2], ["aaaaaaaaaaa", "mp3", 0]]);
});

it("keeps a mixtape whole, as a video, and never writes over a file already there", { timeout: 20000 }, async () => {
  found = [mix, song];
  folder.files["Gospel Mix 2026 - DJ Juma.mp4"] = 1;
  await check();
  fireEvent.click(await screen.findByRole("button", { name: "The whole mixtape as one file" }, SOON));
  fireEvent.change(within(screen.getByRole("region", { name: "To download" })).getAllByLabelText("Format")[0], { target: { value: "mp4" } });
  fireEvent.click(screen.getByLabelText("Number the files in this order"));
  fireEvent.click(screen.getByRole("button", { name: "Download" }));
  await waitFor(() => expect(written).toEqual(["Gospel Mix 2026 - DJ Juma (2).mp4", "Vitu Ndogo - Otile.mp3"]), SOON);
  expect(fetched()[0].tracks).toEqual([]);
});

it("offers the songs of a playlist, and says which links did not work", { timeout: 20000 }, async () => {
  found = [{ ...song, list: { title: "Praise", songs: [song, { ...song, video: "ccccccccccc", title: "Other" }] } }, { link: "https://youtu.be/ddddddddddd", error: "This video is private." }];
  await check();
  fireEvent.click(await screen.findByRole("button", { name: "All 2 songs" }, SOON));
  expect(screen.getByText(/2 Other - Otile\.mp3/)).toBeInTheDocument();
  expect(screen.getByText(/ddddddddddd: This video is private/)).toBeInTheDocument();
});

it("when YouTube refuses the server, the same links are checked through this computer", { timeout: 20000 }, async () => {
  found = [{ link: "https://youtu.be/aaaaaaaaaaa", error: "YouTube is refusing this internet connection: it asks it to sign in." }];
  await check();
  expect(await screen.findByRole("heading", { name: "YouTube refused our server" }, SOON)).toBeInTheDocument();
  const own = vi.fn(async () => { throw new TypeError("Failed to fetch"); });
  vi.stubGlobal("fetch", own);
  fireEvent.click(screen.getByRole("button", { name: "Use this computer" }));
  expect(await screen.findByText(/dukaflow-downloads\.py --always/)).toBeInTheDocument();
  // Once the program is started, everything goes through it; the links are still there to check again.
  own.mockImplementation(async (path, options) => new Response(JSON.stringify(options?.method === "POST" ? { id: "own1", wrong: [] } : { state: "done", items: [song], files: [] })));
  fireEvent.click(screen.getByRole("button", { name: "Use this computer" }));
  expect(await screen.findByText(/through this computer's own internet line/)).toBeInTheDocument();
  api.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Check links" }));
  expect(await screen.findByText(/1 Vitu Ndogo - Otile\.mp3/, {}, SOON)).toBeInTheDocument();
  expect(screen.getByText(/formatted as FAT32/)).toBeInTheDocument();
  expect(api).not.toHaveBeenCalled();
  expect(own.mock.calls.map(([path]) => path)).toContain("http://127.0.0.1:8717/own1/");
});

it("downloads only the songs ticked in a playlist or a mixtape", { timeout: 20000 }, async () => {
  const songs = Array.from({ length: 12 }, (_, n) => ({ ...song, video: `song0000${String(n).padStart(3, "0")}`, title: `Praise ${n + 1}` }));
  found = [{ link: "x", error: "", list: { title: "Praise", songs } }, mix];
  await check();
  const list = within(await screen.findByRole("region", { name: "Praise" }, SOON));
  fireEvent.click(list.getByRole("button", { name: "Choose songs" }));
  expect(list.getByRole("button", { name: "Tick the songs you want" })).toBeDisabled();
  fireEvent.click(list.getByLabelText("All 12 songs"));
  expect(list.getByRole("button", { name: "Add the 12 chosen" })).toBeEnabled();
  fireEvent.click(list.getByLabelText("All 12 songs"));
  fireEvent.click(list.getByLabelText(/^7\. Praise 7/));
  fireEvent.change(list.getByLabelText("Find a song"), { target: { value: "praise 3" } });
  fireEvent.click(list.getByLabelText(/^3\. Praise 3/));
  fireEvent.click(list.getByRole("button", { name: "Add the 2 chosen" }));
  const tape = within(screen.getByRole("region", { name: "Gospel Mix 2026" }));
  fireEvent.click(tape.getByRole("button", { name: "Choose songs" }));
  fireEvent.click(tape.getByLabelText(/^2\. Second/));
  fireEvent.click(tape.getByRole("button", { name: "Add the 1 chosen" }));
  for (const name of [/^1 Praise 3 - Otile\.mp3/, /^2 Praise 7 - Otile\.mp3/, /^3 Second - Ben\.mp3/]) expect(screen.getByText(name)).toBeInTheDocument();
});

it("the total counts a long mixtape for more than a song, and is 100 only when all is saved", () => {
  expect(partDone({ state: "working", step: "Getting it from YouTube", percent: 50 })).toBeCloseTo(0.35);
  expect(partDone({ state: "working", step: "Making the MP3", percent: 0 })).toBeCloseTo(0.7);
  const done = { state: "done", duration: 200 };
  expect(totalDone([done, { state: "working", duration: 1800, progress: 0.5 }])).toBe(55);
  expect(totalDone([done, { state: "working", duration: 1800, progress: 0.999 }])).toBe(99);
  expect(totalDone([done, { ...done, duration: 1800 }])).toBe(100);
  expect(totalDone([done, { state: "failed", duration: 200, progress: 0 }])).toBe(50);
});

it("on this computer three songs come in together, still numbered in order, and an older program is said to be old", { timeout: 20000 }, async () => {
  localStorage.setItem("dukaflow.ownDownloads", "1");
  const songs = [1, 2, 3, 4].map((n) => ({ ...song, video: `song000000${n}`, title: `Praise ${n}` }));
  let running = 0;
  let most = 0;
  vi.stubGlobal("fetch", vi.fn(async (url, options) => {
    const path = url.replace("http://127.0.0.1:8717/", "");
    const json = (body) => new Response(JSON.stringify(body));
    if (!path) return json({ ready: true });
    if (options?.method === "DELETE") { if (path !== "look/") running -= 1; return new Response(null, { status: 204 }); }
    if (path === "look/" && options?.method === "POST") return json({ id: "look", wrong: [] });
    if (path === "fetch/") { running += 1; most = Math.max(most, running); return json({ id: JSON.parse(options.body).video }); }
    if (path.includes("/files/")) return new Response("abcd");
    return json({ state: "done", items: path.startsWith("look") ? songs : [], files: [{ size: 4 }] });
  }));
  render(<MediaDownloadPage />);
  expect(await screen.findByRole("heading", { name: "A newer version is ready" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("YouTube links"), { target: { value: "https://youtu.be/aaaaaaaaaaa" } });
  fireEvent.click(screen.getByRole("button", { name: "Check links" }));
  await screen.findByText(/^4 Praise 4/, {}, SOON);
  fireEvent.click(screen.getByRole("button", { name: "Download" }));
  expect(await screen.findByText("4 files saved in “Music”.", {}, SOON)).toBeInTheDocument();
  expect(most).toBe(3);
  expect([...written].sort()).toEqual([1, 2, 3, 4].map((n) => `${n} Praise ${n} - Otile.mp3`));
});

it("a computer set up before is waited for and connects by itself, without the setup being asked again", { timeout: 20000 }, async () => {
  localStorage.setItem("dukaflow.ownDownloads", "1");
  let runs = false;
  vi.stubGlobal("fetch", vi.fn(async () => {
    if (!runs) throw new TypeError("Failed to fetch");
    return new Response(JSON.stringify({ ready: true, version: 3 }));
  }));
  render(<MediaDownloadPage />);
  expect(await screen.findByRole("heading", { name: "Connecting to this computer" })).toBeInTheDocument();
  expect(screen.queryByText(/--always/)).not.toBeInTheDocument();
  runs = true;
  expect(await screen.findByText(/through this computer's own internet line/, {}, SOON)).toBeInTheDocument();
});

it("a phone downloads through the administrator's computer by itself, and is never shown a terminal command", { timeout: 20000 }, async () => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537.36");
  shared = { online: true, computers: ["c1"], may_link: true };
  found = [song];
  const { unmount } = render(<MediaDownloadPage />);
  expect(await screen.findByText(/nothing to set up on this device/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Use this computer" })).not.toBeInTheDocument();
  unmount();
  shared = { online: false, computers: ["c1"], may_link: true };
  const off = render(<MediaDownloadPage />);
  expect(await screen.findByText(/is off or has no internet/)).toBeInTheDocument();
  off.unmount();
  shared = { online: false, computers: [], may_link: false };
  render(<MediaDownloadPage />);
  expect(await screen.findByText(/Ask the owner or administrator/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Use this computer" })).not.toBeInTheDocument();
});

it("the administrator's computer is linked for the other devices by itself, once, and can be taken back", { timeout: 20000 }, async () => {
  localStorage.setItem("dukaflow.ownDownloads", "1");
  shared = { online: false, computers: [], may_link: true };
  const links = [];
  vi.stubGlobal("fetch", vi.fn(async (url, options) => {
    if (url.endsWith("/link/")) { links.push(JSON.parse(options.body)); return new Response("{}"); }
    return new Response(JSON.stringify({ ready: true, version: 3, links: links.map(({ id }) => id) }));
  }));
  const { unmount } = render(<MediaDownloadPage />);
  expect(await screen.findByText(/other devices download through this computer too/)).toBeInTheDocument();
  await waitFor(() => expect(links).toEqual([{ id: "c1", key: "secret", server: window.location.origin }]));
  unmount();
  shared = { online: true, computers: ["c1"], may_link: true };
  render(<MediaDownloadPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Stop that" }));
  expect(await screen.findByRole("button", { name: "Let them" })).toBeInTheDocument();
  expect(api).toHaveBeenCalledWith("/api/v1/cyber/media/computer/", expect.objectContaining({ method: "DELETE" }));
  expect(links).toHaveLength(1);
});
