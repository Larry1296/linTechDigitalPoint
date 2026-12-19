"""Songs and videos downloaded at the cyber desk: the links read, what a mixtape is, and the program on people's own computers."""
import json
import os
import time
from pathlib import Path

import pytest

from apps.cyber import media_worker

pytestmark = pytest.mark.django_db


def test_links_are_read_once_each_and_only_from_youtube():
    found, wrong = media_worker.read_links("https://youtu.be/dQw4w9WgXcQ?si=x, www.youtube.com/watch?v=dQw4w9WgXcQ\nhttps://music.youtube.com/watch?v=abcdefghijk&list=RDabc "
                                    "https://www.youtube.com/shorts/ABCDEFGHIJK https://www.youtube.com/playlist?list=PL123 hello "
                                    "https://evil.example/watch?v=dQw4w9WgXcQ http://169.254.169.254/?x=youtu.be/dQw4w9WgXcQ")
    assert [(row["video"], row["list"]) for row in found] == [("dQw4w9WgXcQ", ""), ("abcdefghijk", "RDabc"), ("ABCDEFGHIJK", ""), ("", "PL123")]
    assert len(wrong) == 2


def test_facebook_videos_and_reels_are_read_too():
    """2026-12-18, owner: a Facebook reel was refused with "No YouTube link in that"."""
    found, wrong = media_worker.read_links(
        "https://www.facebook.com/reel/1558116279481492 https://m.facebook.com/watch/?ref=x&v=1558116279481492 facebook.com/some.page/videos/a-title/123456789/?x=1 "
        "https://www.facebook.com/share/r/1AbC-dEf/?mibextid=x https://fb.watch/aBc_12/ https://www.facebook.com/share/r/1AbC-dEf/ "
        "https://www.facebook.com/some.page https://facebook.com.evil.example/reel/1558116279481492 https://evil.example/facebook.com/share/r/1AbC")
    assert [(row["video"], row["link"]) for row in found[:2]] == [("fb.1558116279481492", "https://www.facebook.com/reel/1558116279481492"), ("fb.123456789", "facebook.com/some.page/videos/a-title/123456789/?x=1")]
    assert [(row["video"], row["link"]) for row in found[2:]] == [("", "https://www.facebook.com/share/r/1AbC-dEf/"), ("", "https://fb.watch/aBc_12/")]
    assert len(wrong) == 3
    row = media_worker.facebook_row({"id": "12345", "title": "4.6K views · 77 reactions | Praise him 🙏 | Deep Prayer", "uploader": "Deep Prayer", "duration": 9.8})
    assert (row["video"], row["title"], row["artist"]) == ("fb.12345", "Praise him", "Deep Prayer")
    bare = {"id": "12345", "title": "1 view · 2 reactions | Deep Prayer on Reels", "uploader": "Deep Prayer"}
    assert media_worker.facebook_row(bare)["title"] == "Facebook video" and media_worker.facebook_row({**bare, "description": "Sunday service\nmore"})["title"] == "Sunday service"
    assert "private" in media_worker.plain("ERROR: [facebook] 1: No video found. Check if this post is accessible", True)


def test_a_mixtape_is_told_from_a_song():
    song = media_worker.video_row({"id": "a", "title": "Otile Brown - Vitu Ndogo (Official Video)", "channel": "OtileVEVO", "duration": 200})
    assert (song["title"], song["artist"], song["mixtape"]) == ("Vitu Ndogo", "Otile Brown", False)
    for title in ("WILBERFORCE MUSYOKA Skiza *811*274#", "WILBERFORCE MUSYOKA [ Skiza 9045427 ]", "WILBERFORCE MUSYOKA (SMS SKIZA 9045427 TO 811)", "WILBERFORCE MUSYOKA sms skiza 9045427 to 811"):
        assert media_worker.song_name(title, "X") == ("WILBERFORCE MUSYOKA", "X")
    chapters = [{"title": "<Untitled Chapter 1>", "start_time": 0, "end_time": 10}, *({"title": f"{n}. Ann - Song {n}", "start_time": n * 100, "end_time": n * 100 + 100} for n in (1, 2, 3))]
    mix = media_worker.video_row({"id": "b", "title": "Praise - Worship", "channel": "DJ Juma", "duration": 3600, "chapters": chapters})
    assert mix["mixtape"] and [(t["title"], t["artist"]) for t in mix["tracks"]] == [("Song 1", "Ann"), ("Song 2", "Ann"), ("Song 3", "Ann")]
    assert media_worker.video_row({"id": "c", "title": "Gospel NONSTOP", "duration": 3600})["mixtape"]  # no songs listed: asked all the same
    assert "YouTube is refusing" in media_worker.plain("ERROR: [youtube] x: Sign in to confirm you’re not a bot")


def test_the_program_for_the_persons_own_computer_answers_only_this_apps_page(tmp_path, monkeypatch, client):
    """2026-12-16, owner: YouTube refused the server; the page must work as yt-dlp does on their own computer."""
    import threading
    import urllib.error
    import urllib.request
    given = client.get("/api/programs/dukaflow-downloads.py")
    assert given.status_code == 200 and b"def serve()" in given.content
    monkeypatch.setattr(media_worker, "OWN", tmp_path)
    started = []
    monkeypatch.setattr(media_worker.subprocess, "Popen", lambda command, **options: started.append(Path(command[-1])))
    desk = media_worker.ThreadingHTTPServer(("127.0.0.1", 0), media_worker.Desk)
    threading.Thread(target=desk.serve_forever, daemon=True).start()

    def ask(path, body=None, method=None, origin="https://dukaflow.co.ke", **headers):
        request = urllib.request.Request(f"http://127.0.0.1:{desk.server_port}{path}", data=json.dumps(body).encode() if body else None, method=method,
                                         headers={"Origin": origin, **headers})
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                assert answer.headers["Access-Control-Allow-Origin"] == origin
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    try:
        song = {"video": "dQw4w9WgXcQ", "format": "mp3", "title": "T"}
        assert ask("/")[0] == 200
        assert ask("/", origin="https://evil.example")[0] == 403 and ask("/fetch/", song, origin="https://evil.example")[0] == 403
        assert ask("/", Host="evil.example")[0] == 403
        assert ask("/fetch/", {**song, "video": "../../etc/pw"})[0] == 400 and ask("/fetch/", {**song, "video": "fb.../../etc"})[0] == 400 and ask("/look/", {"links": "https://example.com/a"})[0] == 400
        assert not started
        code, made = ask("/fetch/", song)
        at = f"/{json.loads(made)['id']}/"
        assert code == 201 and json.loads(ask(at)[1])["state"] == "waiting"
        (started[0] / "0.mp3").write_bytes(b"abcdef")
        (started[0] / "status.json").write_text(json.dumps({"state": "done", "items": [], "files": [{"size": 6}], "error": ""}))
        assert ask(f"{at}files/0/?from=4") == (200, b"ef") and ask(f"{at}files/1/")[0] == 404 and ask(f"{at}files/job/")[0] == 404
        assert ask(at, method="DELETE")[0] == 204 and ask(at)[0] == 404
    finally:
        desk.shutdown()


def test_a_long_recording_made_in_parts_sounds_exactly_like_one_made_whole(tmp_path, monkeypatch):
    """2026-12-16, owner: make it faster. The joins must not be heard."""
    import subprocess
    tool, folder = media_worker.ffmpeg(), tmp_path / "own-1"
    folder.mkdir()
    (folder / "job.json").write_text("{}")
    source, whole = folder / "source.wav", tmp_path / "whole.mp3"
    subprocess.run([tool, "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc=0.4*sin(t*(800+t*90))|0.3*sin(t*(1200+t*70)):s=44100:d=20", str(source)], check=True)
    job = media_worker.Job(folder)
    job.cores = 4
    joined = job.together(source, job.seconds(source))
    subprocess.run([tool, "-loglevel", "error", "-i", str(source), "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "320k", "-reservoir", "0", "-write_xing", "0",
                    "-id3v2_version", "0", "-map_metadata", "-1", str(whole)], check=True)
    sound = [subprocess.run([tool, "-loglevel", "error", "-i", str(path), "-f", "s16le", "-"], capture_output=True, check=True).stdout for path in (joined, whole)]
    assert len(sound[0]) > 19 * 48000 * 4 and sound[0] == sound[1]
    assert not list(folder.glob("part*.mp3"))


def test_inside_windows_the_program_also_starts_with_windows(monkeypatch):
    """2026-12-17, owner: set up once on a computer, not every time. Windows closes Linux with its last terminal."""
    ran = []
    monkeypatch.setattr(media_worker.subprocess, "run", lambda command, **options: ran.append(command))
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    assert media_worker.with_windows() is False and not ran
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    assert media_worker.with_windows() is True
    assert "GetFolderPath('Startup')" in ran[0][-1] and '-d "Ubuntu" --exec flock -n' in ran[0][-1]
    monkeypatch.setattr(media_worker.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    assert media_worker.with_windows() is False


def test_a_woofer_can_show_the_title_and_artist(tmp_path):
    """2026-12-17, owner: a player with a display must show the title and artist of every song downloaded here."""
    import subprocess
    assert media_worker.song_name("Thank You, Lord 🙏❤️ | 𝐋𝐢𝐯𝐞", "Deep Prayer") == ("Thank You, Lord | Live", "Deep Prayer")
    assert media_worker.song_name("Goodness of God - CeCe Winans", "CeCe Winans") == ("Goodness of God", "CeCe Winans")
    assert media_worker.song_name("Judikay - Omemma", "Judikay") == ("Omemma", "Judikay")
    folder = tmp_path / "own-1"
    folder.mkdir()
    (folder / "job.json").write_text(json.dumps({"format": "mp3"}))
    source, made = folder / "source.wav", folder / "0.mp3"
    subprocess.run([media_worker.ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", str(source)], check=True)
    media_worker.Job(folder).make(source, made, {"title": "Unsteady 🔥", "artist": "George Paul"}, None, True)
    sound = made.read_bytes()
    assert sound[:4] == b"ID3\x03" and b"TIT2" in sound[:200] and b"TPE1" in sound[:200]
    assert sound[-128:-125] == b"TAG" and sound[-125:-95].strip(b"\0 ") == b"Unsteady" and sound[-95:-65].strip(b"\0 ") == b"George Paul"


def test_windows_gets_one_line_that_sets_everything_up(client):
    """2026-12-18, owner: every business uses its own computer, and most have only Windows."""
    given = client.get("/api/programs/dukaflow-downloads.ps1", headers={"host": "localhost:8000"})
    text = given.content.decode("ascii")
    assert given.status_code == 200 and "'http://localhost:8000/api/programs/dukaflow-downloads.py'" in text and "{program}" not in text


def test_the_size_of_a_video_is_known_before_it_is_downloaded(tmp_path):
    """2026-12-19, owner: show the size of each one, and of the whole list."""
    assert media_worker.size_of({"requested_formats": [{"filesize": 900}, {"filesize_approx": 100.5}]}) == 1000
    assert media_worker.size_of({"requested_formats": [{"filesize": 900}, {}]}) == 0 and media_worker.size_of({"filesize": 7}) == 7
    pytest.importorskip("yt_dlp")
    folder = tmp_path / "own-1"
    folder.mkdir()
    (folder / "job.json").write_text("{}")
    at = {"url": "https://example.com/a", "protocol": "https"}
    info = {"id": "a", "title": "T", "extractor": "youtube", "extractor_key": "Youtube", "duration": 10, "format_id": "9", "filesize": 5, "formats": [
        {**at, "format_id": "1", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128, "filesize": 100},
        {**at, "format_id": "2", "ext": "mp4", "vcodec": "avc1.64", "acodec": "none", "height": 1080, "width": 1920, "filesize": 2000},
        {**at, "format_id": "3", "ext": "mp4", "vcodec": "avc1.64", "acodec": "none", "height": 2160, "width": 3840, "filesize": 9000}]}
    job = media_worker.Job(folder)
    assert job.video_size(json.dumps(info), False) == 2100
    assert job.video_size("{}", False) == 0


def test_a_job_that_stopped_says_so_and_old_ones_are_cleared(tmp_path):
    folder, left = tmp_path / "own-1", tmp_path / "own-2"  # the second: what Windows could not delete at the time
    for each in (folder, left):
        each.mkdir()
    old = time.time() - media_worker.KEPT - 5
    for sign in ("seen", "beat"):
        (folder / sign).touch()
    assert media_worker.status(folder)["state"] == "waiting"
    os.utime(folder / "beat", (old, old))
    assert media_worker.status(folder)["state"] == "failed"
    media_worker.sweep(tmp_path)
    assert folder.exists() and left.exists()
    os.utime(folder / "seen", (old, old))
    os.utime(left, (old, old))
    media_worker.sweep(tmp_path)
    assert not folder.exists() and not left.exists()
