// A recording (a church service saved by PRISM or OBS as MP4) made into an MP3 by the browser itself. The file is read
// from the disk a little at a time and never leaves the computer: nothing goes to the server, whatever its size.

// WhatsApp members pay for every MB, so a small file comes first. One channel: speech and singing lose nothing by it.
export const QUALITIES = [
  { id: "small", name: "Small, for WhatsApp (64 kbps)", rate: 64000, channels: 1 },
  { id: "good", name: "Better music (128 kbps)", rate: 128000, channels: 2 },
];

// About how big the MP3 will be, in MB.
export const mp3Size = (seconds, quality) => Math.max(1, Math.round((seconds * quality.rate) / 8 / 1e6));

async function open(file) {
  const { ALL_FORMATS, BlobSource, Input } = await import("mediabunny");
  return new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
}

/** How long the recording is, in seconds. Fails, in plain words, where there is no sound to take. */
export async function recordingLength(file) {
  let input;
  try {
    input = await open(file);
    const sound = await input.getPrimaryAudioTrack();
    if (!sound) throw Object.assign(new Error("This file has no sound in it."), { plain: true });
    if (!(await sound.canDecode())) throw Object.assign(new Error("This browser cannot read its sound. Open this page in Chrome or Edge."), { plain: true });
    return await sound.computeDuration();
  } catch (err) {
    throw err.plain ? err : new Error("This file cannot be read. If PRISM was closed before the recording was stopped, the file may be damaged.", { cause: err });
  } finally { input?.dispose(); }
}

// The old kind of tag (ID3v1, 128 bytes at the end): the only one many woofers and car radios read for their display.
export function oldTag(title, artist) {
  const tag = new Uint8Array(128);
  const put = (text, at, most) => [...String(text || "").normalize("NFKD").replace(/[^\x20-\x7e]/g, "").trim().slice(0, most)].forEach((c, n) => { tag[at + n] = c.charCodeAt(0); });
  put("TAG", 0, 3);
  put(title, 3, 30);
  put(artist, 33, 30);
  tag[127] = 255; // no kind of music given
  return tag;
}

/** The recording's sound as an MP3 (a Blob). onProgress is told 0 to 100; signal stops it. */
export async function toMp3(file, { title, artist, quality, signal, onProgress }) {
  const [{ BufferTarget, Conversion, Mp3OutputFormat, Output, Quality, canEncodeAudio }, { registerMp3Encoder }] = await Promise.all([import("mediabunny"), import("@mediabunny/mp3-encoder")]);
  if (!(await canEncodeAudio("mp3"))) registerMp3Encoder();
  const input = await open(file);
  const stop = () => { void conversion?.cancel(); };
  let conversion;
  try {
    const output = new Output({ format: new Mp3OutputFormat(), target: new BufferTarget() });
    conversion = await Conversion.init({ input, output, tracks: "primary", showWarnings: false, video: { discard: true },
      audio: { codec: "mp3", quality: new Quality({ bitrate: quality.rate, bitrateMode: "constant" }), numberOfChannels: quality.channels, forceTranscode: true },
      tags: { title, ...(artist ? { artist } : {}) } });
    if (!conversion.isValid) throw new Error("This browser cannot make the MP3. Open this page in Chrome or Edge.");
    conversion.onProgress = (part) => onProgress?.(Math.min(99, Math.floor(part * 100)));
    signal.addEventListener("abort", stop, { once: true });
    signal.throwIfAborted();
    await conversion.execute();
    return new Blob([output.target.buffer, oldTag(title, artist)], { type: "audio/mpeg" });
  } catch (err) {
    if (signal.aborted) throw new DOMException("Stopped", "AbortError");
    throw err;
  } finally {
    signal.removeEventListener("abort", stop);
    input.dispose();
  }
}
