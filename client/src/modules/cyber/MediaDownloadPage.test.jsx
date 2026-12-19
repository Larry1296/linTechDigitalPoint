import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("../../core/api/client", () => ({ apiUrl: (path) => path }));
import { fileNames, inMb, itemSize, listSize, partDone, readTracks, totalDone } from "./mediaFiles";
import { MediaDownloadPage } from "./MediaDownloadPage";

const song = { link: "https://youtu.be/aaaaaaaaaaa", error: "", video: "aaaaaaaaaaa", title: "Vitu Ndogo", artist: "Otile", duration: 200, mixtape: false, tracks: [] };
const mix = { link: "https://youtu.be/bbbbbbbbbbb", error: "", video: "bbbbbbbbbbb", title: "Gospel Mix 2026", artist: "DJ Juma", duration: 3600, mixtape: true,
  tracks: [{ title: "First", artist: "Ann", start: 0, end: 200 }, { title: "Second", artist: "Ben", start: 200, end: 400 }] };
const SOON = { timeout: 8000 }; // the page asks the server every second and a half
let folder, written, found, asked, program;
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
  const jobs = [];
  asked = [];
  program = vi.fn(async (url, options) => {
    const path = url.replace("http://127.0.0.1:8717/", "");
    const json = (body) => new Response(JSON.stringify(body));
    if (!path) return json({ ready: true, version: 6 });
    if (options?.method === "POST") {
      jobs.push(JSON.parse(options.body));
      if (path === "fetch/") asked.push(jobs.at(-1));
      return json({ id: `j${jobs.length - 1}`, wrong: [] });
    }
    if (options?.method === "DELETE") return new Response(null, { status: 204 });
    if (path.includes("/files/")) return new Response("abcd");
    const last = jobs[Number(path.slice(1, -1))];
    return json(last.links ? { state: "done", items: found, files: [] } : { state: "done", items: [], files: (last.tracks.length ? last.tracks : [1]).map(() => ({ size: 4 })) });
  });
  vi.stubGlobal("fetch", program);
});
afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); vi.unstubAllGlobals(); delete window.showDirectoryPicker; });

const check = async () => {
  render(<MediaDownloadPage />);
  fireEvent.change(await screen.findByLabelText("YouTube or Facebook links"), { target: { value: "https://youtu.be/aaaaaaaaaaa https://youtu.be/bbbbbbbbbbb" } });
  fireEvent.click(screen.getByRole("button", { name: "Check links" }));
};
const fetched = () => asked;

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

it("knows each size and how much of the whole is downloaded", () => {
  const mp3 = { format: "mp3", duration: 137.5, tracks: [] }; // 5.5 MB at 320 kbps
  const ten = Array.from({ length: 10 }, (_, n) => ({ ...mp3, state: n < 3 ? "done" : "", progress: n === 3 ? 0.5 : 0 }));
  expect(inMb(itemSize(mp3))).toBe("5.5 MB");
  const { all, done, unknown } = listSize(ten);
  expect([inMb(all), inMb(done), unknown, totalDone(ten)]).toEqual(["55 MB", "19.3 MB", 0, 35]);
  expect([inMb(123.4e6), inMb(1.254e9)]).toEqual(["123 MB", "1.25 GB"]);
  const mp4 = { ...mp3, format: "mp4" };
  expect(listSize([mp4, mp3])).toMatchObject({ all: 5.5e6, unknown: 1 });
  expect([itemSize({ ...mp4, heard: 7e6 }), itemSize({ ...mp4, size: 8e6, heard: 7e6 }), itemSize({ ...mp4, size: 8e6, saved: 9e6 })]).toEqual([7e6, 8e6, 9e6]);
  expect(itemSize({ ...mix, format: "mp4", split: true, size: 36e6 })).toBeCloseTo(4e6);
});

it("shows every song's size, the total, and the size of a video", { timeout: 20000 }, async () => {
  found = [{ ...song, size: 30e6 }, { ...song, video: "ccccccccccc", title: "Other", size: 0 }];
  await check();
  expect(await screen.findByText(/^1 Vitu Ndogo - Otile\.mp3 · 3:20 · 8 MB$/, {}, SOON)).toBeInTheDocument();
  const list = within(screen.getByRole("region", { name: "To download" }));
  const total = () => list.getByText("Total size:").parentElement;
  expect(total()).toHaveTextContent("Total size: 16 MB");
  const formats = list.getAllByLabelText("Format");
  fireEvent.change(formats[0], { target: { value: "mp4" } });
  fireEvent.change(formats[1], { target: { value: "mp4" } });
  expect(list.getByText(/^1 Vitu Ndogo.* · about 30 MB$/)).toBeInTheDocument();
  expect(total()).toHaveTextContent("Total size: about 30 MB and 1 whose size shows once it starts");
  fireEvent.click(list.getByRole("button", { name: "Download" }));
  expect(await screen.findByText("2 of 2 finished", {}, SOON)).toBeInTheDocument();
  expect(list.getByText(/MB of .*downloaded$/)).toBeInTheDocument();
});

it("downloads three songs together, still numbered in order", { timeout: 20000 }, async () => {
  found = [1, 2, 3, 4].map((n) => ({ ...song, video: `song000000${n}`, title: `Praise ${n}` }));
  let running = 0;
  let most = 0;
  const usual = program.getMockImplementation();
  program.mockImplementation(async (url, options) => {
    if (url.endsWith("/fetch/")) { running += 1; most = Math.max(most, running); }
    if (/\/j\d+\/$/.test(url) && options?.method === "DELETE") running -= 1;
    return usual(url, options);
  });
  await check();
  await screen.findByText(/^4 Praise 4/, {}, SOON);
  running = 0;
  fireEvent.click(screen.getByRole("button", { name: "Download" }));
  expect(await screen.findByText("4 files saved in “Music”.", {}, SOON)).toBeInTheDocument();
  expect(most).toBe(3);
  expect([...written].sort()).toEqual([1, 2, 3, 4].map((n) => `${n} Praise ${n} - Otile.mp3`));
});

it("a new business is shown every step for its own computer, and the page connects by itself", { timeout: 20000 }, async () => {
  const usual = program.getMockImplementation();
  program.mockImplementation(async () => { throw new TypeError("Failed to fetch"); });
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537.36");
  render(<MediaDownloadPage />);
  expect(await screen.findByRole("heading", { name: "Set up this computer to download" })).toBeInTheDocument();
  expect(screen.getByText(/^irm http.*\/api\/programs\/dukaflow-downloads\.ps1 \| iex$/)).toBeInTheDocument();
  expect(screen.queryByLabelText("YouTube or Facebook links")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/This computer has/), { target: { value: "linux" } });
  expect(screen.getByText(/dukaflow-downloads\.py --always/)).toBeInTheDocument();
  program.mockImplementation(usual);
  expect(await screen.findByLabelText("YouTube or Facebook links", {}, SOON)).toBeInTheDocument();
  expect(screen.getByText(/through this computer and its own internet/)).toBeInTheDocument();
});

it("a computer set up before is waited for, without the setup being shown as new", async () => {
  localStorage.setItem("dukaflow.ownDownloads", "1");
  program.mockImplementation(async () => { throw new TypeError("Failed to fetch"); });
  render(<MediaDownloadPage />);
  expect(await screen.findByRole("heading", { name: "Connecting to this computer" })).toBeInTheDocument();
  expect(screen.queryByText(/dukaflow-downloads/)).not.toBeInTheDocument();
});

it.each([["Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537.36", 5], ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1", 5]])("does not open on a phone or tablet", (agent, touch) => {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(agent);
  Object.defineProperty(navigator, "maxTouchPoints", { value: touch, configurable: true });
  render(<MediaDownloadPage />);
  expect(screen.getByRole("heading", { name: "Open this page on a computer" })).toBeInTheDocument();
  expect(screen.queryByText(/Recording to MP3/)).not.toBeInTheDocument();
  expect(program).not.toHaveBeenCalled();
  delete navigator.maxTouchPoints;
});

it("connects again by itself when the program stopped meanwhile", { timeout: 20000 }, async () => {
  found = [song];
  const usual = program.getMockImplementation();
  render(<MediaDownloadPage />);
  fireEvent.change(await screen.findByLabelText("YouTube or Facebook links"), { target: { value: "https://youtu.be/aaaaaaaaaaa" } });
  program.mockImplementation(async () => { throw new TypeError("Failed to fetch"); });
  fireEvent.click(screen.getByRole("button", { name: "Check links" }));
  expect(await screen.findByRole("heading", { name: "Connecting to this computer" })).toBeInTheDocument();
  program.mockImplementation(usual);
  expect(await screen.findByLabelText("YouTube or Facebook links", {}, SOON)).toHaveValue("https://youtu.be/aaaaaaaaaaa");
});
