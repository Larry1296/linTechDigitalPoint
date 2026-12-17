import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiBlob: vi.fn(), apiUrl: (path) => path }));
vi.mock("./recordingMp3", async (original) => ({ ...(await original()), recordingLength: vi.fn(), toMp3: vi.fn() }));
import { api } from "../../core/api/client";
import { mp3Size, oldTag, QUALITIES, recordingLength, toMp3 } from "./recordingMp3";
import { RecordingToMp3 } from "./RecordingToMp3";

afterEach(() => { delete window.showDirectoryPicker; });
const recording = (name) => new File(["x"], name, { type: "video/mp4" });

it("a service is made into a named MP3 in the chosen folder, with nothing sent to the server", async () => {
  const written = {};
  window.showDirectoryPicker = vi.fn(async () => ({ name: "Church", removeEntry: async () => {}, getFileHandle: async (name, options) => {
    if (!options?.create) throw new DOMException("none", "NotFoundError");
    return { createWritable: async () => ({ write: async (data) => { written[name] = data; }, close: async () => {}, abort: async () => {} }) };
  } }));
  recordingLength.mockImplementation(async (file) => { if (file.name === "broken.mp4") throw new Error("This file cannot be read."); return 7200; });
  toMp3.mockResolvedValue(new Blob(["mp3"], { type: "audio/mpeg" }));
  render(<RecordingToMp3 />);
  fireEvent.change(screen.getByLabelText("Recordings"), { target: { files: [recording("2026-12-13 10-01-56.mp4"), recording("broken.mp4")] } });
  expect(await screen.findByText(/2 h 0 min · MP3 about 58 MB/)).toBeInTheDocument();
  expect(await screen.findByText("This file cannot be read.")).toBeInTheDocument();
  fireEvent.change(screen.getByDisplayValue("2026-12-13 10-01-56"), { target: { value: "Sunday Service: 13 Dec" } });
  fireEvent.click(screen.getByRole("button", { name: "Make MP3" }));
  expect(await screen.findByText(/1 MP3 saved in “Church”/)).toBeInTheDocument();
  expect(Object.keys(written)).toEqual(["Sunday Service 13 Dec.mp3"]);
  expect(toMp3).toHaveBeenCalledTimes(1);
  expect(api).not.toHaveBeenCalled();
});

it("says how big the MP3 will be", () => {
  expect(QUALITIES.map((quality) => mp3Size(3600, quality))).toEqual([29, 58]);
});

it("carries its name for a woofer's display", () => {
  const tag = new TextDecoder().decode(oldTag("Sunday Service 🙏", "Grace Church"));
  expect(oldTag("a", "b")).toHaveLength(128);
  expect(tag.slice(0, 45).replaceAll("\0", "_")).toBe("TAGSunday Service________________Grace Church");
});
