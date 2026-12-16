"""Looks up and downloads YouTube links with yt-dlp, as a process of its own: python media_worker.py <job folder>.

It runs apart from the web server (media.py starts it), so a long download never holds a web request and a restart of
a web worker never stops it. It needs no Django and no database: the job folder holds job.json (what to do) and the
worker writes status.json (how far it is) and the finished files, which the page then fetches in pieces.
"""
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ABANDONED = 15 * 60  # seconds nobody has asked about a running job (the page was closed) before it is given up
LIST_LIMIT = 100  # songs read from one playlist
MIX_WORDS = re.compile(r"\b(mix|mixx+|mixtape|mix tape|megamix|non ?-?stop|nonstop|dj set|medley|compilation|full album)\b", re.I)
JUNK = re.compile(r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|remaster(ed)?|4k|hd|hq|mv|m/v)\b[^\)\]]*[\)\]]", re.I)
# Ringtone codes in Kenyan titles: "Skiza *811*274#", "[ Skiza 9045427 ]", "(SMS SKIZA 123 to 811)".
SKIZA = re.compile(r"\s*[\(\[][^\)\]]*\bskiza\b[^\)\]]*[\)\]]|\s*[-|]?\s*\b(?:sms\s+|dial\s+)?skiza\b(?:\s+(?:code|tune))?[\s:]*[*#\d]+(?:\s+to\s+811)?", re.I)
UNNAMED = re.compile(r"^<untitled", re.I)


def tidy(text):
    return " ".join(str(text or "").split()).strip(" -–—|")


def song_name(title, channel=""):
    """("Title", "Artist") out of a video's title, usually "Artist - Title (Official Video)"; else the channel is the artist."""
    clean = tidy(SKIZA.sub("", JUNK.sub("", str(title or "")))) or tidy(title)
    parts = re.split(r"\s+[-–—]\s+", clean, maxsplit=1)
    if len(parts) == 2 and all(parts):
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
        return ("YouTube is refusing our server right now: it asks it to sign in. Try again later. If it keeps happening, the app's "
                "administrator needs to give the server YouTube cookies or a proxy.")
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
                os.killpg(os.getpgrp(), signal.SIGKILL)
            time.sleep(3)

    def youtube(self, **options):
        import yt_dlp
        base = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 20, "retries": 5,
                "fragment_retries": 5, "cachedir": str(self.folder.parent / "cache"), "ffmpeg_location": ffmpeg(), "color": "never"}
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
        for n, link in enumerate(links):
            self.say(state="working", step=f"Checking link {n + 1} of {len(links)}", percent=round(100 * n / len(links)))
            item = {"link": link["link"], "error": ""}
            try:
                if link["video"]:
                    info = self.youtube().extract_info(f"https://www.youtube.com/watch?v={link['video']}", download=False)
                    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                        raise ValueError("live")
                    item.update(video_row(info))
                if link["list"]:
                    item["list"] = self.songs(link)
            except Exception as error:
                if "video" not in item:  # the song itself was read: only its list could not be
                    item["error"] = "This is live now: download it once it has ended." if str(error) == "live" else plain(error)
            self.say(items=[*self.status["items"], item])
        self.say(state="done", step="", percent=100)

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
        tool.extract_info(f"https://www.youtube.com/watch?v={self.work['video']}", download=True)
        source = next((p for p in self.folder.glob("source.*") if p.suffix not in (".part", ".ytdl")), None)
        if not source:
            raise ValueError("larger than max-filesize")
        tracks = self.work["tracks"]
        pieces = tracks or [self.work]
        for n, piece in enumerate(pieces):
            self.say(step=f"Cutting song {n + 1} of {len(pieces)}" if tracks else "Making the MP3" if audio else "Finishing the video",
                     percent=round(100 * n / len(pieces)))
            made = self.folder / f"{n}.{self.work['format']}"
            self.make(source, made, piece, n + 1 if tracks else None, audio)
            self.say(files=[*self.status["files"], {"size": made.stat().st_size}])
        source.unlink()
        self.say(state="done", step="", percent=100)

    def make(self, source, made, piece, number, audio):
        cut = ["-ss", str(piece["start"]), "-to", str(piece["end"])] if number else []
        tags = ["-metadata", f"title={piece['title']}", "-metadata", f"artist={piece['artist']}"]
        if number:
            tags += ["-metadata", f"album={self.work['title']}", "-metadata", f"track={number}"]
        how = ["-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"] if audio else ["-c", "copy", "-movflags", "+faststart"]
        # The last song may end a little after the sound does, so nothing here depends on the exact end.
        done = subprocess.run([ffmpeg(), "-y", "-nostdin", "-loglevel", "error", *cut, "-i", str(source), "-map_metadata", "-1", "-map_chapters", "-1",
                               *tags, *how, str(made)], capture_output=True, text=True)
        if done.returncode or not made.exists() or not made.stat().st_size:
            raise RuntimeError(f"the file could not be made ({done.stderr.strip()[-150:]})")

    def run(self):
        threading.Thread(target=self.beat, daemon=True).start()
        self.say()
        # One download at a time on the server (and one lookup), so it keeps its strength for the tills.
        with open(self.folder.parent / f"{self.work['kind']}.lock", "w") as turn:
            fcntl.flock(turn, fcntl.LOCK_EX)
            try:
                self.look() if self.work["kind"] == "look" else self.fetch()
            except Exception as error:
                self.say(state="failed", step="", error=plain(error))


if __name__ == "__main__":
    os.nice(10)
    Job(sys.argv[1]).run()
