"""The downloads program of a person's own computer: looks up and downloads YouTube and Facebook links with yt-dlp.

YouTube refuses servers in data centres but not a home or shop line, so every computer runs its own (2026-12-16, owner:
"the app should act the same way as when i use yt-dlp"). It is set up once (media_windows.ps1 on Windows, --always on
Linux). It answers the downloads page on 127.0.0.1 only, to this app's own address only, and fetches nothing but YouTube
and Facebook videos and reels (2026-12-18, owner).

Each job is a process of its own, this same file with a job folder: job.json says what to do, and the worker writes
status.json (how far it is) and the finished files, which the page then fetches in pieces. It needs no Django.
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
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

try:
    import fcntl
except ImportError:  # Windows: no queue
    fcntl = None

VERSION = 6  # raised when the program on people's own computers is worth getting again; the page asks them to
ABANDONED = 15 * 60  # seconds nobody has asked about a running job (the page was closed) before it is given up
LIST_LIMIT = 100  # songs read from one playlist
PIECE = 8 * 1024 * 1024  # a file is sent in pieces, so no request is long enough to be cut off
KEPT = 2 * 60 * 60
FRAME, SAMPLES, FRAME_BYTES = 0.024, 1152, 960  # one MP3 frame at 48 kHz and 320 kbps: 24 ms, always 960 bytes
LONG = 10 * 60  # seconds from which one file is made in parts, all the processor's cores together
SILENT = 60  # seconds without a sign of life before a running job counts as stopped (e.g. the server restarted)
MOST_LINKS = 50
LINK = re.compile(r"(?:https?://)?(?:www\.|m\.|music\.)?(?:youtube(?:-nocookie)?\.com|youtu\.be)/\S+", re.I)
VIDEO = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})(?![\w-])", re.I)
# A Facebook reel or video with its number in the link, or the short link its Share button copies, which hides the number.
FACEBOOK = re.compile(r"(?:https?://)?(?:(?:www|m|web|mbasic)\.)?facebook\.com/(?:reels?/|watch/?\?(?:\S*&)?v=|video\.php\?(?:\S*&)?v=|[^/\s?#]+/videos/(?:[^/\s?#]+/)?)(\d{5,25})(?!\d)\S*", re.I)
SHARED = re.compile(r"(?:https?://)?(?:(?:(?:www|m|web)\.)?(facebook\.com/share/(?:[rv]/)?[\w-]+)|(fb\.watch/[\w-]+))/?(?:[?#]\S*)?", re.I)
KNOWN = re.compile(r"[\w-]{11}|fb\.\d{5,25}")  # a video's name here: YouTube's own, or "fb." and Facebook's number
COUNTS = re.compile(r"^(?:[\d.,]+\s*[KMB]?\s+(?:views?|reactions?|comments?|shares?)\s*(?:·\s*)?)+\|\s*", re.I)
LIST = re.compile(r"[?&]list=([\w-]{2,80})", re.I)
MIX_WORDS = re.compile(r"\b(mix|mixx+|mixtape|mix tape|megamix|non ?-?stop|nonstop|dj set|medley|compilation|full album)\b", re.I)
JUNK = re.compile(r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|remaster(ed)?|4k|hd|hq|mv|m/v)\b[^\)\]]*[\)\]]", re.I)
# Ringtone codes in Kenyan titles: "Skiza *811*274#", "[ Skiza 9045427 ]", "(SMS SKIZA 123 to 811)".
SKIZA = re.compile(r"\s*[\(\[][^\)\]]*\bskiza\b[^\)\]]*[\)\]]|\s*[-|]?\s*\b(?:sms\s+|dial\s+)?skiza\b(?:\s+(?:code|tune))?[\s:]*[*#\d]+(?:\s+to\s+811)?", re.I)
QUOTES = str.maketrans("‘’“”–—", "''\"\"--")
JOINERS = "\u200b\u200d\ufe0e\ufe0f\u20e3" + "".join(map(chr, range(0x1F3FB, 0x1F400)))  # what holds an emoji together
UNNAMED = re.compile(r"^<untitled", re.I)


def read_links(text):
    """The YouTube and Facebook links in what was pasted, each once: ([{link, video, list}], [what is not one]).
    A shared Facebook link has neither video nor list: Facebook says which video it is when it is looked at."""
    found, wrong, seen = [], [], set()
    for word in str(text or "").replace(",", " ").split():
        match = LINK.fullmatch(word)
        video, songs = (VIDEO.search(word), LIST.search(word)) if match else (None, None)
        key = (video and video[1], songs and songs[1])
        if reel := FACEBOOK.fullmatch(word):
            key = (f"fb.{reel[1]}", None)
        elif shared := SHARED.fullmatch(word):
            address = f"https://www.{shared[1]}/" if shared[1] else f"https://{shared[2]}/"
            if address not in seen:
                seen.add(address)
                found.append({"link": address, "video": "", "list": ""})
            continue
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
            # Windows keeps a file that was still open when its folder was deleted: such a folder has no "seen" any more.
            sign = folder / "seen" if (folder / "seen").exists() else folder
            if folder.is_dir() and time.time() - sign.stat().st_mtime > KEPT:
                shutil.rmtree(folder, ignore_errors=True)
        except FileNotFoundError:
            pass


def patiently(do):
    """Windows refuses to replace a file in the moment another process reads it, and the other way round."""
    for _ in range(50):
        try:
            return do()
        except PermissionError:
            time.sleep(0.02)
    return do()


def read(folder):
    try:
        return json.loads(patiently((folder / "status.json").read_text))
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
            data.update(state="failed", error="The downloads program stopped in the middle of this one. Try it again.")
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


def address(video):
    return f"https://www.facebook.com/watch/?v={video[3:]}" if video.startswith("fb.") else f"https://www.youtube.com/watch?v={video}"


def facebook_row(info):
    """Facebook gives "4.6K views · 77 reactions | What it says | Who posted it" as the title, or only who posted it."""
    who = tidy(info.get("uploader"))
    title = tidy(re.sub(r"\s+on Reels$", "", COUNTS.sub("", str(info.get("title") or ""))))
    if who and title.endswith(f"| {who}"):
        title = tidy(title[:-len(who)])
    if not title or title in (who, "Facebook"):
        title = tidy((str(info.get("description") or "").strip().splitlines() or [""])[0]) or "Facebook video"
    return {"video": f"fb.{info['id']}", "title": title[:120].strip(), "artist": who, "duration": info.get("duration") or 0, "mixtape": False, "tracks": []}


def video_row(info):
    title, artist = song_name(info.get("title"), info.get("channel") or info.get("uploader"))
    if info.get("track"):
        title, artist = tidy(info["track"]), tidy(", ".join(info.get("artists") or []) or info.get("artist") or artist)
    seconds, tracks = info.get("duration") or 0, tracks_of(info)
    mixtape = seconds >= 600 and (len(tracks) >= 3 or bool(MIX_WORDS.search(str(info.get("title") or ""))))
    if mixtape:  # a mixtape keeps its own name: "Artist - Title" rarely fits it
        title, artist = tidy(info.get("title")), tidy(info.get("channel") or info.get("uploader"))
    return {"video": info["id"], "title": title, "artist": artist, "duration": seconds, "mixtape": mixtape, "tracks": tracks if mixtape else []}


def plain(error, facebook=False):
    """yt-dlp's error in words for the person at the desk."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error))
    low = text.lower()
    if facebook:
        if any(words in low for words in ("http error 429", "too many requests", "temporarily blocked")):
            return "Facebook is refusing this internet connection for now. Wait a while and try again."
        if "age-restricted" in low:
            return "Facebook only shows this video to signed-in adults."
        if any(words in low for words in ("no video found", "cannot parse data", "unsupported url", "log in", "logged-in", "logged in", "login", "registered users", "not available", "unavailable", "private", "http error 404")):
            return "Facebook does not show this one to everybody: it is private, removed, or not a video. Only public videos and reels can be downloaded."
        if "larger than max-filesize" in low:
            return "This video is too big to download here."
        return "Facebook did not give this one: " + re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*\S+:\s*)?", "", text)[:200]
    if "not a bot" in low or "http error 429" in low or "too many requests" in low:
        return "YouTube is refusing this internet connection for now. Wait a while, or connect the computer to another line, such as a phone's hotspot."
    if "failed to extract any player response" in low:
        return "YouTube is refusing to answer from here. Try again in a moment."
    for words, said in (("private video", "This video is private."), ("confirm your age", "YouTube only shows this video to signed-in adults."),
                        ("members-only", "This video is only for the channel's paying members."), ("not available in your country", "This video is blocked in this country."),
                        ("copyright", "This video was taken down over copyright."), ("playlist does not exist", "This playlist does not exist or is private."),
                        ("unavailable", "This video is not available."), ("http error 403", "YouTube refused the download. Try again in a moment."),
                        ("larger than max-filesize", "This video is too big to download here.")):
        if words in low:
            return said
    return "YouTube did not give this one: " + re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*\S+:\s*)?", "", text)[:200]


def choice(audio, facebook):
    """MP3: the best sound there is. MP4: up to 1080p as H.264 with AAC, which every TV, phone and car plays."""
    if audio:
        return {"format": "bestaudio/best"}
    # Facebook's sharper versions are AV1, which many TVs and phones do not play; its "hd" is H.264.
    return {"format": "hd/sd/b/bv*+ba" if facebook else "bv*+ba/b", "format_sort": ["res:1080", "vcodec:h264", "acodec:aac"], "merge_output_format": "mp4"}


def size_of(info):
    """Bytes of what yt-dlp chose, picture and sound together; 0 when the site does not say."""
    sizes = [part.get("filesize") or part.get("filesize_approx") or 0 for part in info.get("requested_formats") or [info]]
    return int(sum(sizes)) if all(sizes) else 0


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
        # How many run at once.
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
            patiently(lambda: part.replace(self.folder / "status.json"))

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
        deno = shutil.which("deno", path=f"{Path(sys.executable).parent}{os.pathsep}{Path(sys.executable).parent / 'Scripts'}{os.pathsep}{os.environ.get('PATH', '')}")
        if deno:  # YouTube's own scripts are run with it
            base["js_runtimes"] = {"deno": {"path": deno}}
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
        facebook = link["video"].startswith("fb.") or not (link["video"] or link["list"])
        try:
            if link["video"] or facebook:
                tool = self.youtube()
                info = tool.extract_info(address(link["video"]) if link["video"] else link["link"], download=False)
                if facebook and (info.get("extractor_key") != "Facebook" or not KNOWN.fullmatch(f"fb.{info.get('id')}")):
                    raise ValueError("no video found")  # a shared photo, post or page
                if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                    raise ValueError("live")
                item.update(facebook_row(info) if facebook else video_row(info))
                # Kept for the download, so the site is not asked the same thing twice.
                kept = json.dumps(tool.sanitize_info(info))
                item["size"] = self.video_size(kept, facebook)
                part = self.cache / f"{item['video']}.{uuid4().hex}"
                part.write_text(kept)
                part.replace(self.known(item["video"]))
            if link["list"]:
                item["list"] = self.songs(link)
        except Exception as error:
            if "video" not in item:  # the song itself was read: only its list could not be
                item["error"] = "This is live now: download it once it has ended." if str(error) == "live" else plain(error, facebook)
        return item

    def video_size(self, kept, facebook):
        """How big it would be as an MP4, from what the site already said. (An MP3's size follows from its length.)"""
        try:
            return size_of(self.youtube(**choice(False, facebook)).process_ie_result(self.afresh(kept), download=False))
        except Exception:  # only the size is missing then: the page shows it once the download starts
            return 0

    @staticmethod
    def afresh(kept):
        """What was learnt about a video, without the format chosen at the time."""
        info = json.loads(kept)
        for old in ("requested_formats", "requested_downloads", "requested_subtitles", "format", "format_id", "filepath", "_filename", "filesize", "filesize_approx"):
            info.pop(old, None)
        return info

    def known(self, video):
        return self.cache / f"{video}.info.json"

    def get(self, tool):
        """Downloads with what checking the link already learnt, if that is fresh; else the site is asked."""
        known = self.known(self.work["video"])
        try:
            fresh = time.time() - known.stat().st_mtime < KEPT
        except FileNotFoundError:
            fresh = False
        if fresh:
            info = self.afresh(known.read_text())
            known.unlink(missing_ok=True)  # once: if YouTube refuses these addresses, the next try asks for new ones
            tool.process_ie_result(info, download=True)
        else:
            tool.extract_info(address(self.work["video"]), download=True)

    def songs(self, link):
        address = (f"https://www.youtube.com/watch?v={link['video']}&list={link['list']}" if link["video"]
                   else f"https://www.youtube.com/playlist?list={link['list']}")
        found = self.youtube(extract_flat=True, noplaylist=False, playlistend=LIST_LIMIT).extract_info(address, download=False)
        songs = [video_row(entry) for entry in found.get("entries") or [] if entry and entry.get("id") and entry.get("title") not in ("[Private video]", "[Deleted video]")]
        if not songs:
            raise ValueError("playlist does not exist")
        return {"title": tidy(found.get("title")), "songs": songs}

    def fetch(self):
        audio, site = self.work["format"] == "mp3", "Facebook" if self.work["video"].startswith("fb.") else "YouTube"

        def progress(data):
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            if data.get("status") == "downloading" and total and time.time() - self.said > 1:
                self.said = time.time()
                parts[data.get("filename")] = total  # the picture and the sound come as two files
                self.say(percent=min(99, round(100 * (data.get("downloaded_bytes") or 0) / total)), **({} if audio else {"size": int(sum(parts.values()))}))
        self.said, parts = 0, {}
        self.say(state="working", step=f"Getting it from {site}")
        tool = self.youtube(outtmpl=str(self.folder / "source.%(ext)s"), progress_hooks=[progress], max_filesize=4 * 1024 ** 3, **choice(audio, site == "Facebook"))
        for left in (2, 1, 0):
            try:
                self.get(tool)
                break
            except Exception as error:
                # The site now and then refuses the file it just offered: asked afresh, it gives a new address.
                if not left or "403" not in str(error):
                    raise
                for part in self.folder.glob("source.*"):
                    part.unlink()
                self.say(step=f"{site} refused it; asking again", percent=0)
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
        done = subprocess.run([ffmpeg(), "-y", "-nostdin", "-loglevel", "error", *words], capture_output=True, encoding="utf-8", errors="replace")
        if done.returncode:
            raise RuntimeError(f"the file could not be made ({done.stderr.strip()[-150:]})")

    def seconds(self, source):
        said = subprocess.run([ffmpeg(), "-nostdin", "-hide_banner", "-i", str(source)], capture_output=True, encoding="utf-8", errors="replace").stderr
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
                self.say(state="failed", step="", error=plain(error, self.work.get("video", "").startswith("fb.")))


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


class Desk(BaseHTTPRequestHandler):
    """The downloads page's questions, answered on this computer."""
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
            return self.send(200, {"ready": True, "version": VERSION})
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
            work, wrong = self.read_work(urlsplit(self.path).path.strip("/"), asked)
        except (ValueError, KeyError, TypeError) as error:
            self.close_connection = True
            return self.send(400, {"detail": str(error) if type(error) is ValueError else "The page asked for something this program does not know. Get the newest one."})
        sweep(OWN)
        job = uuid4()
        folder = OWN / f"own-{job.hex}"
        folder.mkdir(mode=0o700, parents=True)
        (folder / "job.json").write_text(json.dumps(work))
        for sign in ("seen", "beat"):
            (folder / sign).touch()
        # On Windows this program has no window at all; its jobs get a hidden one, which ffmpeg and the others then share.
        python, hidden = (str(Path(sys.executable).with_name("python.exe")), subprocess.CREATE_NO_WINDOW) if os.name == "nt" else (sys.executable, 0)
        subprocess.Popen([python, str(Path(__file__).resolve()), str(folder)], start_new_session=True, creationflags=hidden, env={**os.environ, "MEDIA_SLOTS": "3"}, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self.send(201, {"id": str(job), "wrong": wrong})

    def read_work(self, path, asked):
        if path == "look":
            links, wrong = read_links(asked["links"])
            if not links or len(links) > MOST_LINKS:
                raise ValueError("No YouTube or Facebook video link in that." if not links else f"Paste {MOST_LINKS} links or fewer at a time.")
            return {"kind": "look", "links": links}, wrong
        if path != "fetch" or asked["format"] not in ("mp3", "mp4") or not KNOWN.fullmatch(asked["video"]):
            raise KeyError(path)
        words = lambda row: {"title": str(row["title"])[:200], "artist": str(row.get("artist") or "")[:200]}  # noqa: E731
        tracks = [{**words(t), "start": float(t["start"]), "end": float(t["end"])} for t in (asked.get("tracks") or [])[:200]]
        return {"kind": "fetch", "video": asked["video"], "format": asked["format"], **words(asked), "tracks": tracks}, []


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # on Windows that would let a second copy take the same address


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
        desk = Server(("127.0.0.1", PORT), Desk)
    except OSError:
        sys.exit("It is already running. Go back to the downloads page.")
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
