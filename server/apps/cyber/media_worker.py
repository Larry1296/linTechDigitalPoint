"""Looks up and downloads YouTube links with yt-dlp, as a process of its own: python media_worker.py <job folder>.

It runs apart from the web server (media.py starts it), so a long download never holds a web request and a restart of
a web worker never stops it. It needs no Django and no database: the job folder holds job.json (what to do) and the
worker writes status.json (how far it is) and the finished files, which the page then fetches in pieces.

The same file also runs on the person's own computer (python3 dukaflow-downloads.py), because YouTube refuses servers in
data centres but not a home or shop line (2026-12-16, owner: "the app should act the same way as when i use yt-dlp").
There it answers the downloads page on 127.0.0.1 only, to this app's own address only, and fetches nothing but YouTube.

Once the page has linked it to the business, that program also downloads for the business's other devices (2026-12-18):
it asks the app's server for their jobs and sends the finished files there. It only ever calls out; nothing calls in.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

try:
    import fcntl
except ImportError:  # Windows: one person's computer needs no queue
    fcntl = None

VERSION = 3  # raised when the program on people's own computers is worth getting again; the page asks them to
ABANDONED = 15 * 60  # seconds nobody has asked about a running job (the page was closed) before it is given up
LIST_LIMIT = 100  # songs read from one playlist
PIECE = 8 * 1024 * 1024  # a file is sent in pieces, so no request is long enough to be cut off
SENT = 1024 * 1024  # a linked computer sends in smaller ones: a home line is slow upwards
KEPT = 2 * 60 * 60
FRAME, SAMPLES, FRAME_BYTES = 0.024, 1152, 960  # one MP3 frame at 48 kHz and 320 kbps: 24 ms, always 960 bytes
LONG = 10 * 60  # seconds from which one file is made in parts, all the processor's cores together
SILENT = 60  # seconds without a sign of life before a running job counts as stopped (e.g. the server restarted)
MOST_LINKS = 50
LINK = re.compile(r"(?:https?://)?(?:www\.|m\.|music\.)?(?:youtube(?:-nocookie)?\.com|youtu\.be)/\S+", re.I)
VIDEO = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})(?![\w-])", re.I)
LIST = re.compile(r"[?&]list=([\w-]{2,80})", re.I)
MIX_WORDS = re.compile(r"\b(mix|mixx+|mixtape|mix tape|megamix|non ?-?stop|nonstop|dj set|medley|compilation|full album)\b", re.I)
JUNK = re.compile(r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|remaster(ed)?|4k|hd|hq|mv|m/v)\b[^\)\]]*[\)\]]", re.I)
# Ringtone codes in Kenyan titles: "Skiza *811*274#", "[ Skiza 9045427 ]", "(SMS SKIZA 123 to 811)".
SKIZA = re.compile(r"\s*[\(\[][^\)\]]*\bskiza\b[^\)\]]*[\)\]]|\s*[-|]?\s*\b(?:sms\s+|dial\s+)?skiza\b(?:\s+(?:code|tune))?[\s:]*[*#\d]+(?:\s+to\s+811)?", re.I)
QUOTES = str.maketrans("‘’“”–—", "''\"\"--")
JOINERS = "\u200b\u200d\ufe0e\ufe0f\u20e3" + "".join(map(chr, range(0x1F3FB, 0x1F400)))  # what holds an emoji together
UNNAMED = re.compile(r"^<untitled", re.I)


def read_links(text):
    """The YouTube links in what was pasted, each once: ([{link, video, list}], [what is not one])."""
    found, wrong, seen = [], [], set()
    for word in str(text or "").replace(",", " ").split():
        match = LINK.fullmatch(word)
        video, songs = (VIDEO.search(word), LIST.search(word)) if match else (None, None)
        key = (video and video[1], songs and songs[1])
        if not any(key):
            if "." in word or "/" in word:
                wrong.append(word[:200])
        elif key not in seen:
            seen.add(key)
            found.append({"link": word[:300], "video": key[0] or "", "list": key[1] or ""})
    return found, wrong


def sweep(root):
    """Clears the jobs nobody has asked about for two hours."""
    for known in (root / "cache").glob("*.info.json"):
        try:
            if time.time() - known.stat().st_mtime > KEPT:
                known.unlink()
        except FileNotFoundError:
            pass
    for folder in root.glob("*-*"):
        try:
            if folder.is_dir() and time.time() - (folder / "seen").stat().st_mtime > KEPT:
                shutil.rmtree(folder, ignore_errors=True)
        except FileNotFoundError:
            pass


def read(folder):
    try:
        return json.loads((folder / "status.json").read_text())
    except FileNotFoundError:
        return {"state": "waiting", "step": "", "percent": 0, "items": [], "files": [], "error": ""}


def status(folder):
    data = read(folder)
    if data["state"] in ("waiting", "working"):
        try:
            silent = time.time() - (folder / "beat").stat().st_mtime
        except FileNotFoundError:
            silent = SILENT + 1
        if silent > SILENT:
            data.update(state="failed", error="The server stopped in the middle of this one. Try it again.")
    return data


def simple(text):
    """Letters the small display of a woofer or car radio can show: no emojis, fancy letters as ordinary ones."""
    text = unicodedata.normalize("NFKC", str(text or "")).translate(QUOTES)
    return " ".join("".join(" " if unicodedata.category(c) in ("So", "Cs", "Co", "Cn") else c for c in text if c not in JOINERS).split())


def tidy(text):
    return simple(text).strip(" -–—|")


def song_name(title, channel=""):
    """("Title", "Artist") out of a video's title, usually "Artist - Title (Official Video)"; else the channel is the artist."""
    clean = tidy(SKIZA.sub("", JUNK.sub("", str(title or "")))) or tidy(title)
    parts = re.split(r"\s+[-–—]\s+", clean, maxsplit=1)
    if len(parts) == 2 and all(parts):
        # "Title - Artist": the channel's own name tells which side is the artist.
        left, right, own = (re.sub(r"\W+", "", words).lower() for words in (*parts, str(channel or "")))
        if len(right) > 3 and own and (right in own or own in right) and not (left in own or own in left):
            return tidy(parts[0]), tidy(parts[1])
        return tidy(parts[1]), tidy(parts[0])
    return clean, tidy(re.sub(r"(\s+-\s+Topic|VEVO)$", "", str(channel or "")))


def tracks_of(info):
    """The songs in a mixtape with their times, from the video's chapters or the track list in its description."""
    found = []
    for chapter in info.get("chapters") or []:
        name = tidy(re.sub(r"^\s*\d{1,3}\s*[.):]\s+", "", str(chapter.get("title") or "")))
        start, end = float(chapter.get("start_time") or 0), float(chapter.get("end_time") or 0)
        if end - start < 5 or UNNAMED.match(name) or not name:
            continue
        title, artist = song_name(name)
        found.append({"title": title, "artist": artist, "start": start, "end": end})
    return found


def video_row(info):
    title, artist = song_name(info.get("title"), info.get("channel") or info.get("uploader"))
    if info.get("track"):
        title, artist = tidy(info["track"]), tidy(", ".join(info.get("artists") or []) or info.get("artist") or artist)
    seconds, tracks = info.get("duration") or 0, tracks_of(info)
    mixtape = seconds >= 600 and (len(tracks) >= 3 or bool(MIX_WORDS.search(str(info.get("title") or ""))))
    if mixtape:  # a mixtape keeps its own name: "Artist - Title" rarely fits it
        title, artist = tidy(info.get("title")), tidy(info.get("channel") or info.get("uploader"))
    return {"video": info["id"], "title": title, "artist": artist, "duration": seconds, "mixtape": mixtape, "tracks": tracks if mixtape else []}


def plain(error):
    """yt-dlp's error in words for the person at the desk."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error))
    low = text.lower()
    if "not a bot" in low or "http error 429" in low or "too many requests" in low:
        return ("YouTube is refusing this internet connection: it asks it to sign in. It does this to servers, not to ordinary home and shop lines.")
    if "failed to extract any player response" in low:
        return "YouTube is refusing to answer from here. Try again in a moment."
    for words, said in (("private video", "This video is private."), ("confirm your age", "YouTube only shows this video to signed-in adults."),
                        ("members-only", "This video is only for the channel's paying members."), ("not available in your country", "This video is blocked in the server's country."),
                        ("copyright", "This video was taken down over copyright."), ("playlist does not exist", "This playlist does not exist or is private."),
                        ("unavailable", "This video is not available."), ("http error 403", "YouTube refused the download. Try again in a moment."),
                        ("larger than max-filesize", "This video is too big to download here.")):
        if words in low:
            return said
    return "YouTube did not give this one: " + re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*\S+:\s*)?", "", text)[:200]


def ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


class Job:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.cache = self.folder.parent / "cache"
        self.cache.mkdir(exist_ok=True)
        # How many run at once: one on the server, which must keep its strength for the tills; more on a person's own computer.
        self.slots = max(int(os.environ.get("MEDIA_SLOTS") or 1), 1)
        self.cores = os.cpu_count() or 1
        self.work = json.loads((self.folder / "job.json").read_text())
        self.status = {"state": "waiting", "step": "", "percent": 0, "items": [], "files": [], "error": ""}
        self.lock = threading.Lock()

    def say(self, **changes):
        with self.lock:
            self.status.update(changes)
            part = self.folder / "status.part"
            part.write_text(json.dumps(self.status))
            part.replace(self.folder / "status.json")

    def beat(self):
        """Shows the job is alive, and ends it (with any ffmpeg it runs) once it is cancelled or nobody waits for it."""
        while True:
            try:
                gone = time.time() - (self.folder / "seen").stat().st_mtime > ABANDONED
                (self.folder / "beat").touch()
            except FileNotFoundError:
                gone = True
            if gone:
                shutil.rmtree(self.folder, ignore_errors=True)
                if hasattr(os, "killpg"):
                    os.killpg(os.getpgrp(), signal.SIGKILL)
                os._exit(1)
            time.sleep(3)

    def youtube(self, **options):
        import yt_dlp
        base = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 20, "retries": 5,
                "fragment_retries": 5, "cachedir": str(self.cache), "ffmpeg_location": ffmpeg(), "color": "never"}
        deno = shutil.which("deno", path=f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}")
        if deno:  # YouTube's own scripts are run with it
            base["js_runtimes"] = {"deno": {"path": deno}}
        if os.environ.get("YTDLP_PROXY"):
            base["proxy"] = os.environ["YTDLP_PROXY"]
        cookies = os.environ.get("YTDLP_COOKIES")
        if cookies and os.path.exists(cookies):  # a copy: yt-dlp writes to it, and Render's secret files are read-only
            base["cookiefile"] = shutil.copyfile(cookies, self.folder / "cookies.txt")
        return yt_dlp.YoutubeDL({**base, **options})

    def look(self):
        links = self.work["links"]
        with ThreadPoolExecutor(self.slots + 1 if self.slots > 1 else 1) as pool:
            self.say(state="working", step=f"Checking link 1 of {len(links)}")
            for n, item in enumerate(pool.map(self.look_at, links), 1):  # in the order pasted
                self.say(items=[*self.status["items"], item], step=f"Checking link {min(n + 1, len(links))} of {len(links)}", percent=round(100 * n / len(links)))
        self.say(state="done", step="", percent=100)

    def look_at(self, link):
        item = {"link": link["link"], "error": ""}
        try:
            if link["video"]:
                tool = self.youtube()
                info = tool.extract_info(f"https://www.youtube.com/watch?v={link['video']}", download=False)
                if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                    raise ValueError("live")
                item.update(video_row(info))
                # Kept for the download, so YouTube is not asked the same thing twice.
                part = self.cache / f"{link['video']}.{uuid4().hex}"
                part.write_text(json.dumps(tool.sanitize_info(info)))
                part.replace(self.known(link["video"]))
            if link["list"]:
                item["list"] = self.songs(link)
        except Exception as error:
            if "video" not in item:  # the song itself was read: only its list could not be
                item["error"] = "This is live now: download it once it has ended." if str(error) == "live" else plain(error)
        return item

    def known(self, video):
        return self.cache / f"{video}.info.json"

    def get(self, tool):
        """Downloads with what checking the link already learnt, if that is fresh; else YouTube is asked."""
        known = self.known(self.work["video"])
        try:
            fresh = time.time() - known.stat().st_mtime < KEPT
        except FileNotFoundError:
            fresh = False
        if fresh:
            info = json.loads(known.read_text())
            known.unlink(missing_ok=True)  # once: if YouTube refuses these addresses, the next try asks for new ones
            for old in ("requested_formats", "requested_downloads", "requested_subtitles", "format", "format_id", "filepath", "_filename"):
                info.pop(old, None)
            tool.process_ie_result(info, download=True)
        else:
            tool.extract_info(f"https://www.youtube.com/watch?v={self.work['video']}", download=True)

    def songs(self, link):
        address = (f"https://www.youtube.com/watch?v={link['video']}&list={link['list']}" if link["video"]
                   else f"https://www.youtube.com/playlist?list={link['list']}")
        found = self.youtube(extract_flat=True, noplaylist=False, playlistend=LIST_LIMIT).extract_info(address, download=False)
        songs = [video_row(entry) for entry in found.get("entries") or [] if entry and entry.get("id") and entry.get("title") not in ("[Private video]", "[Deleted video]")]
        if not songs:
            raise ValueError("playlist does not exist")
        return {"title": tidy(found.get("title")), "songs": songs}

    def fetch(self):
        audio = self.work["format"] == "mp3"

        def progress(data):
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            if data.get("status") == "downloading" and total and time.time() - self.said > 1:
                self.said = time.time()
                self.say(percent=min(99, round(100 * (data.get("downloaded_bytes") or 0) / total)))
        self.said = 0
        self.say(state="working", step="Getting it from YouTube")
        # MP3: the best sound there is. MP4: up to 1080p as H.264 with AAC, which every TV, phone and car plays.
        choice = {"format": "bestaudio/best"} if audio else {"format": "bv*+ba/b", "format_sort": ["res:1080", "vcodec:h264", "acodec:aac"], "merge_output_format": "mp4"}
        tool = self.youtube(outtmpl=str(self.folder / "source.%(ext)s"), progress_hooks=[progress], max_filesize=4 * 1024 ** 3, **choice)
        for left in (2, 1, 0):
            try:
                self.get(tool)
                break
            except Exception as error:
                # YouTube now and then refuses the file it just offered: asked afresh, it gives a new address.
                if not left or "403" not in str(error):
                    raise
                for part in self.folder.glob("source.*"):
                    part.unlink()
                self.say(step="YouTube refused it; asking again", percent=0)
                time.sleep(4)
        source = next((p for p in self.folder.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
        if not source:
            raise ValueError("larger than max-filesize")
        tracks = self.work["tracks"]
        pieces = tracks or [self.work]
        self.say(step=f"Cutting {len(pieces)} songs" if tracks else "Making the MP3" if audio else "Finishing the video", percent=0)

        def one(n):
            made = self.folder / f"{n}.{self.work['format']}"
            self.make(source, made, pieces[n], n + 1 if tracks else None, audio)
            return made.stat().st_size
        with ThreadPoolExecutor(self.cores if tracks and audio else 1) as pool:
            for size in pool.map(one, range(len(pieces))):
                files = [*self.status["files"], {"size": size}]
                self.say(files=files, percent=round(100 * len(files) / len(pieces)))
        source.unlink()
        (self.folder / "joined.mp3").unlink(missing_ok=True)
        self.say(state="done", step="", percent=100)

    def make(self, source, made, piece, number, audio):
        cut = ["-ss", str(piece["start"]), "-to", str(piece["end"])] if number else []
        tags = ["-metadata", f"title={simple(piece['title'])}", "-metadata", f"artist={simple(piece['artist'])}"]
        if number:
            tags += ["-metadata", f"album={simple(self.work['title'])}", "-metadata", f"track={number}"]
        how = ["-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"] if audio else ["-c", "copy", "-movflags", "+faststart"]
        if audio and not number and self.cores >= 4:
            seconds = self.seconds(source)
            if seconds >= LONG:
                source, how = self.together(source, seconds), ["-c", "copy", "-id3v2_version", "3"]
        if audio:  # also the old kind of tag, the only one many woofers and car radios read for their display
            how = [*how, "-write_id3v1", "1"]
        # The last song may end a little after the sound does, so nothing here depends on the exact end.
        self.tool(*cut, "-i", str(source), "-map_metadata", "-1", "-map_chapters", "-1", *tags, *how, str(made))
        if not made.exists() or not made.stat().st_size:
            raise RuntimeError("the file could not be made")

    def tool(self, *words):
        done = subprocess.run([ffmpeg(), "-y", "-nostdin", "-loglevel", "error", *words], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"the file could not be made ({done.stderr.strip()[-150:]})")

    def seconds(self, source):
        said = subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", "-i", str(source)], capture_output=True, text=True).stderr
        time_ = re.search(r"Duration: (\d+):(\d+):([\d.]+)", said)
        return int(time_[1]) * 3600 + int(time_[2]) * 60 + float(time_[3]) if time_ else 0

    def together(self, source, seconds):
        """A long recording as MP3 sound, its parts made at the same time, one on each core, and joined without a gap.

        MP3 is a row of frames, and at 320 kbps each stands on its own (no bit reservoir) and is exactly 960 bytes. Every
        part starts a few frames early, so the encoder is already settled where the part begins; those frames are then
        left out, and what is joined is what one long encoding would have given."""
        early = 20
        each = int(seconds / FRAME / self.cores) + 1
        made = [self.folder / f"part{n}.mp3" for n in range(self.cores)]

        def one(n):
            start = max(n * each - early, 0)
            # Counted in samples, not sought by time: the source's times are rounded, which shifts a part by a millisecond.
            end = "" if n == self.cores - 1 else f":end_sample={((n + 1) * each + early) * SAMPLES}"
            self.tool("-i", str(source), "-af", f"aresample=48000,atrim=start_sample={start * SAMPLES}{end},asetpts=PTS-STARTPTS", "-vn", "-map_metadata", "-1", "-ar", "48000", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "320k", "-reservoir", "0",
                      "-write_xing", "0", "-id3v2_version", "0", "-f", "mp3", str(made[n]))
        with ThreadPoolExecutor(self.cores) as pool:
            for n, _ in enumerate(pool.map(one, range(self.cores)), 1):
                self.say(percent=round(90 * n / self.cores))
        joined = self.folder / "joined.mp3"
        with joined.open("wb") as out:
            for n, part in enumerate(made):
                with part.open("rb") as sound:
                    sound.seek((n * each - max(n * each - early, 0)) * FRAME_BYTES)
                    left = each * FRAME_BYTES if n < self.cores - 1 else -1
                    if left > 0:
                        shutil.copyfileobj(_Only(sound, left), out)
                    else:
                        shutil.copyfileobj(sound, out)
                part.unlink()
        return joined

    def turn(self):
        """Waits for one of the places there are; it is given back when the process ends, however it ends."""
        while True:
            for n in range(self.slots):
                place = open(self.folder.parent / f"{self.work['kind']}-{n}.lock", "w")
                try:
                    if fcntl:
                        fcntl.flock(place, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return place
                except BlockingIOError:
                    place.close()
            time.sleep(0.5)

    def run(self):
        threading.Thread(target=self.beat, daemon=True).start()
        self.say()
        with self.turn():
            try:
                self.look() if self.work["kind"] == "look" else self.fetch()
            except Exception as error:
                self.say(state="failed", step="", error=plain(error))


class _Only:
    """The next ``left`` bytes of a file, as a file."""

    def __init__(self, file, left):
        self.file, self.left = file, left

    def read(self, size=-1):
        data = self.file.read(min(size, self.left) if size >= 0 else self.left)
        self.left -= len(data)
        return data


PORT = 8717
ORIGINS = ("https://dukaflow.co.ke", "https://www.dukaflow.co.ke", "http://localhost:5173", "http://127.0.0.1:5173")
OWN = Path(tempfile.gettempdir()) / "dukaflow-downloads"


def read_work(path, asked):
    """(the job, the links that are not YouTube's) out of what was asked; nothing but YouTube is ever fetched."""
    if path == "look":
        links, wrong = read_links(asked["links"])
        if not links or len(links) > MOST_LINKS:
            raise ValueError("No YouTube link in that." if not links else f"Paste {MOST_LINKS} links or fewer at a time.")
        return {"kind": "look", "links": links}, wrong
    if path != "fetch" or asked["format"] not in ("mp3", "mp4") or not re.fullmatch(r"[\w-]{11}", asked["video"]):
        raise KeyError(path)
    words = lambda row: {"title": str(row["title"])[:200], "artist": str(row.get("artist") or "")[:200]}  # noqa: E731
    tracks = [{**words(t), "start": float(t["start"]), "end": float(t["end"])} for t in (asked.get("tracks") or [])[:200]]
    return {"kind": "fetch", "video": asked["video"], "format": asked["format"], **words(asked), "tracks": tracks}, []


def begin(work):
    """Starts a job on this computer; returns its id."""
    sweep(OWN)
    job = uuid4()
    folder = OWN / f"own-{job.hex}"
    folder.mkdir(mode=0o700, parents=True)
    (folder / "job.json").write_text(json.dumps(work))
    for sign in ("seen", "beat"):
        (folder / sign).touch()
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(folder)], start_new_session=True, env={**os.environ, "MEDIA_SLOTS": "3"}, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return job


LINKS = Path(__file__).resolve().with_name("dukaflow-links.json")  # the businesses this computer downloads for, with its keys
APP = re.compile(r"https://(?:(?:api|www)\.)?dukaflow\.co\.ke|http://(?:localhost|127\.0\.0\.1):\d{2,5}")
ASK = 3  # seconds between asking for other devices' jobs
writing = threading.Lock()


def links():
    try:
        return json.loads(LINKS.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def keep_link(name, link):
    """Remembers a link, or forgets it (None). Only this person can read the file: it holds the keys."""
    with writing:
        now = {**links(), name: link}
        if link is None:
            del now[name]
        part = LINKS.with_suffix(".part")
        part.unlink(missing_ok=True)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            json.dump(now, file)
        part.replace(LINKS)


def call(link, path, body, method="POST", patience=0):
    """Asks the app's server; for up to ``patience`` seconds again, when the internet or the server is briefly away."""
    raw = isinstance(body, bytes)
    until = time.time() + patience
    while True:
        request = urllib.request.Request(f"{link['server']}/api/programs/downloads/{path}", data=body if raw else json.dumps(body).encode(), method=method,
                                         headers={"X-Downloads-Key": link["key"], "User-Agent": f"DukaFlow-Downloads/{VERSION}",
                                                  "Content-Type": "application/octet-stream" if raw else "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60 if raw else 20) as answer:
                return json.loads(answer.read() or b"{}")
        except (OSError, ValueError) as error:  # urllib's own errors are OSErrors
            if isinstance(error, urllib.error.HTTPError) and error.code < 500 or time.time() > until:
                raise
        time.sleep(2)


def carry(link, given):
    """One job of another device: done here, its progress told to the server, its files sent there."""
    at, folder = f"{given['id']}/", None
    try:
        work = given["work"]
        asked = {"links": " ".join(row["link"] for row in work["links"])} if work["kind"] == "look" else work
        folder = OWN / f"own-{begin(read_work(work['kind'], asked)[0]).hex}"
        while True:
            (folder / "seen").touch()
            now = status(folder)
            if now["state"] == "done":
                deliver(link, at, folder, now, work.get("format"))
            call(link, at, now, patience=45)
            if now["state"] in ("done", "failed"):
                return
            time.sleep(1)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if not (isinstance(error, urllib.error.HTTPError) and error.code in (404, 410)):  # those: stopped there, or no longer linked
            try:
                call(link, at, {"state": "failed", "step": "", "percent": 0, "items": [], "files": [], "error": "The computer that downloads for you could not send this one. Try it again."})
            except (OSError, ValueError):
                pass
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)  # its worker, if still at it, sees it gone and stops


def deliver(link, at, folder, now, kind):
    whole = sum(file["size"] for file in now["files"])
    sent, told = 0, 0
    for number, file in enumerate(now["files"]):
        with (folder / f"{number}.{kind}").open("rb") as made:
            for start in range(0, file["size"], SENT):
                if time.time() - told > 2:
                    told = time.time()
                    (folder / "seen").touch()
                    call(link, at, {**now, "state": "working", "step": "Sending it to you", "percent": min(99, 100 * sent // whole)}, patience=45)
                piece = made.read(SENT)
                call(link, f"{at}files/{number}/?from={start}", piece, method="PUT", patience=45)
                sent += len(piece)


def look_for_work():
    """For as long as the program runs: other devices' jobs, taken from the server and done here."""
    while True:
        for name, link in links().items():
            try:
                given = call(link, "next/", {})
                if given.get("id"):
                    threading.Thread(target=carry, args=(link, given), daemon=True).start()
            except urllib.error.HTTPError as error:
                if error.code == 410:
                    keep_link(name, None)
            except (OSError, ValueError):
                pass  # no internet just now
        time.sleep(ASK)


class Desk(BaseHTTPRequestHandler):
    """The downloads page's questions, answered on this computer: the same addresses and answers as media.py's."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, code, body=b"", kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        if self.headers.get("Origin") in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def ours(self):
        """Only this app's page in a browser on this computer: no other website, and no other name for this computer."""
        if self.headers.get("Origin") in ORIGINS and self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            return True
        self.close_connection = True
        self.send(403, {"detail": "Only DukaFlow's downloads page may use this."})
        return False

    def job(self):
        """(folder, what follows the job's id in the address)."""
        parts = urlsplit(self.path).path.strip("/").split("/")
        try:
            folder = OWN / f"own-{UUID(parts[0]).hex}"
            (folder / "job.json").stat()
            (folder / "seen").touch()
        except (ValueError, FileNotFoundError):
            self.send(404, {"detail": "This download is no longer here. Start it again."})
            return None, []
        return folder, parts[1:]

    def do_OPTIONS(self):
        if self.ours():
            self.send(204)

    def do_GET(self):
        if not self.ours():
            return None
        if urlsplit(self.path).path == "/":
            return self.send(200, {"ready": True, "version": VERSION, "links": list(links())})
        folder, rest = self.job()
        if not folder:
            return None
        if not rest:
            return self.send(200, status(folder))
        work = json.loads((folder / "job.json").read_text())
        path = folder / f"{rest[-1]}.{work.get('format')}"
        if not rest[-1].isdigit() or int(rest[-1]) >= len(read(folder)["files"]) or not path.exists():
            return self.send(404, {"detail": "That file is not ready."})
        at = parse_qs(urlsplit(self.path).query).get("from", ["0"])[0]
        with path.open("rb") as file:
            file.seek(int(at) if at.isdigit() else 0)
            return self.send(200, file.read(PIECE), "application/octet-stream")

    def do_DELETE(self):
        if self.ours():
            folder, _ = self.job()
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
                self.send(204)

    def do_POST(self):
        if not self.ours():
            return None
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 200_000:
                raise ValueError("That is too much at once.")
            asked = json.loads(self.rfile.read(size))
            path = urlsplit(self.path).path.strip("/")
            if path == "link":
                if not APP.fullmatch(asked["server"]) or not re.fullmatch(r"[\w-]{20,100}", asked["key"]):
                    raise KeyError(path)
                keep_link(str(UUID(asked["id"])), {"server": asked["server"], "key": asked["key"]})
                return self.send(201, {})
            work, wrong = read_work(path, asked)
        except (ValueError, KeyError, TypeError) as error:
            self.close_connection = True
            return self.send(400, {"detail": str(error) if type(error) is ValueError else "The page asked for something this program does not know. Get the newest one."})
        job = begin(work)
        return self.send(201, {"id": str(job), "wrong": wrong})


def with_windows():
    """Inside Windows (WSL), Linux only runs while something in Windows uses it: it is not started when the person signs
    in, and is closed again soon after the last terminal is. So a shortcut in Windows' own Startup folder, without a
    window, starts it at sign-in and keeps it open. Returns whether that is in place."""
    distro = os.environ.get("WSL_DISTRO_NAME")
    if not distro:
        return False
    # The lock lets only one of them stay, however often this is set up.
    held = f'-d "{distro}" --exec flock -n "{Path(__file__).resolve().parent / "awake.lock"}" sleep infinity'
    quoted = held.replace("'", "''")
    script = ("$ErrorActionPreference = 'Stop'; $at = Join-Path ([Environment]::GetFolderPath('Startup')) 'DukaFlow downloads.lnk'; "
              "$link = (New-Object -ComObject WScript.Shell).CreateShortcut($at); $link.TargetPath = \"$env:SystemRoot\\System32\\conhost.exe\"; "
              f"$link.Arguments = '--headless wsl.exe {quoted}'; $link.Save(); Start-Process $at")
    shell = shutil.which("powershell.exe") or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        subprocess.run([shell, "-NoProfile", "-Command", script], check=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        print("Windows did not let this start by itself. After Windows starts, open the Linux terminal and leave it open while downloading.")
        return False
    return True


def always():
    """Starts by itself from now on, each time this computer does (Linux with systemd, also inside Windows)."""
    unit = Path.home() / ".config/systemd/user/dukaflow-downloads.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(f"[Unit]\nDescription=DukaFlow downloads\n[Service]\nExecStart=\"{sys.executable}\" \"{Path(__file__).resolve()}\"\nRestart=on-failure\n"
                    "[Install]\nWantedBy=default.target\n")
    for command in (["daemon-reload"], ["enable", unit.name], ["restart", unit.name]):
        subprocess.run(["systemctl", "--user", *command], check=True)
    windows = with_windows()
    print("Ready, and it will start by itself from now on. Go back to the downloads page.\n"
          "To remove it: systemctl --user disable --now dukaflow-downloads"
          + (", and delete “DukaFlow downloads” from the Windows Startup folder (Windows+R, shell:startup)" if windows else ""))


def serve():
    try:
        import yt_dlp  # noqa: F401
        ffmpeg()
    except ImportError:
        sys.exit('This needs yt-dlp and ffmpeg. Install them, then start this again:\n  python3 -m pip install -U "yt-dlp[default]" deno imageio-ffmpeg')
    if "--always" in sys.argv:
        return always()
    OWN.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        desk = ThreadingHTTPServer(("127.0.0.1", PORT), Desk)
    except OSError:
        sys.exit("It is already running. Go back to the downloads page.")
    threading.Thread(target=look_for_work, daemon=True).start()
    print("Ready. Keep this window open and go back to the downloads page. Press Ctrl+C to stop.", flush=True)
    try:
        desk.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] != "--always":
        if hasattr(os, "nice"):
            os.nice(10)
        Job(sys.argv[1]).run()
    else:
        serve()
