"""Songs and videos downloaded at the cyber desk: the links read, what a mixtape is, and who may fetch which file."""
import json
import os
import time

import pytest

from apps.cyber import media, media_worker

from .test_income import cyber  # noqa: F401

pytestmark = pytest.mark.django_db
BASE = "/api/v1/cyber/media/"


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(media, "ROOT", tmp_path)
    monkeypatch.setattr(media.subprocess, "Popen", lambda command, **options: started.append((media.Path(command[-1]), options)))
    return started


def test_links_are_read_once_each_and_only_from_youtube():
    found, wrong = media.read_links("https://youtu.be/dQw4w9WgXcQ?si=x, www.youtube.com/watch?v=dQw4w9WgXcQ\nhttps://music.youtube.com/watch?v=abcdefghijk&list=RDabc "
                                    "https://www.youtube.com/shorts/ABCDEFGHIJK https://www.youtube.com/playlist?list=PL123 hello "
                                    "https://evil.example/watch?v=dQw4w9WgXcQ http://169.254.169.254/?x=youtu.be/dQw4w9WgXcQ")
    assert [(row["video"], row["list"]) for row in found] == [("dQw4w9WgXcQ", ""), ("abcdefghijk", "RDabc"), ("ABCDEFGHIJK", ""), ("", "PL123")]
    assert len(wrong) == 2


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


def test_a_download_is_fetched_in_pieces_by_the_one_who_started_it(cyber, jobs, monkeypatch):  # noqa: F811
    owner, till, *_ = cyber
    monkeypatch.setattr(media, "PIECE", 4)
    made = till.post(f"{BASE}fetch/", {"video": "dQw4w9WgXcQ", "format": "mp3", "title": "T"}, format="json")
    assert made.status_code == 201, made.content
    folder, options = jobs[0]
    assert not {"DB_PASSWORD", "SECRET_KEY"} & set(options["env"])
    at = f"{BASE}{made.json()['id']}/"
    assert till.get(at).json()["state"] == "waiting"
    assert owner.get(at).status_code == 404
    assert till.get(f"{at}files/0/").status_code == 404  # not finished yet

    (folder / "0.mp3").write_bytes(b"abcdef")
    (folder / "status.json").write_text(json.dumps({"state": "done", "items": [], "files": [{"size": 6}], "error": ""}))
    assert [till.get(f"{at}files/0/?from={n}").content for n in (0, 4, 6)] == [b"abcd", b"ef", b""]
    assert till.delete(at).status_code == 204 and not folder.exists()
    assert till.get(at).status_code == 404


def test_a_stopped_job_says_so_and_old_ones_are_cleared(cyber, jobs):  # noqa: F811
    _, till, *_ = cyber
    body = {"links": "https://youtu.be/dQw4w9WgXcQ"}
    made = till.post(f"{BASE}look/", body, format="json").json()
    folder = jobs[0][0]
    old = time.time() - media_worker.KEPT - 5
    os.utime(folder / "beat", (old, old))
    assert till.get(f"{BASE}{made['id']}/").json()["state"] == "failed"
    os.utime(folder / "seen", (old, old))
    for _ in range(media.MOST_JOBS):
        assert till.post(f"{BASE}look/", body, format="json").status_code == 201
    assert not folder.exists()
    assert till.post(f"{BASE}look/", body, format="json").status_code == 400  # enough at once
    assert till.post(f"{BASE}look/", {"links": "https://example.com/x"}, format="json").status_code == 400


def test_only_those_who_do_services_may_download(cyber, jobs):  # noqa: F811
    from rest_framework.test import APIClient
    assert APIClient().post(f"{BASE}look/", {"links": "https://youtu.be/dQw4w9WgXcQ"}, format="json").status_code in (401, 403)
    assert not jobs


def test_the_program_for_the_persons_own_computer_answers_only_this_apps_page(tmp_path, monkeypatch, client):
    """2026-12-16, owner: YouTube refused the server; the page must work as yt-dlp does on their own computer."""
    import threading
    import urllib.error
    import urllib.request
    given = client.get("/api/programs/dukaflow-downloads.py")
    assert given.status_code == 200 and b"def serve()" in given.content
    monkeypatch.setattr(media_worker, "OWN", tmp_path)
    started = []
    monkeypatch.setattr(media_worker.subprocess, "Popen", lambda command, **options: started.append(media.Path(command[-1])))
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
        assert ask("/fetch/", {**song, "video": "../../etc/pw"})[0] == 400 and ask("/look/", {"links": "https://example.com/a"})[0] == 400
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


def test_a_phone_downloads_through_the_computer_the_owner_set_up(cyber, jobs, tmp_path, monkeypatch, live_server):  # noqa: F811
    """2026-12-18, owner: once the administrator has set up a computer, every other device must download by itself.
    The real program talks to the real server here; only YouTube is left out."""
    import threading

    from apps.tenancy.models import DownloadComputer, Membership
    owner, phone, org, *_ = cyber
    assert phone.get(f"{BASE}computer/").json() == {"online": False, "computers": [], "may_link": False}
    assert phone.post(f"{BASE}computer/").status_code == 403 and phone.delete(f"{BASE}computer/").status_code == 403
    made = owner.post(f"{BASE}computer/").json()
    monkeypatch.setattr(media_worker, "OWN", tmp_path / "computer")
    monkeypatch.setattr(media_worker, "LINKS", tmp_path / "links.json")
    media_worker.keep_link(made["id"], {"server": live_server.url, "key": made["key"]})
    assert (tmp_path / "links.json").stat().st_mode & 0o077 == 0
    link = media_worker.links()[made["id"]]
    assert made["key"] not in str(DownloadComputer.objects.values().get())

    assert media_worker.call(link, "next/", {}) == {}
    assert phone.get(f"{BASE}computer/").json()["online"] is True
    song = {"video": "dQw4w9WgXcQ", "format": "mp3", "title": "T", "artist": "A"}
    at = f"{BASE}{phone.post(f'{BASE}fetch/', song, format='json').json()['id']}/"
    assert not jobs and phone.get(at).json()["state"] == "waiting"  # left to the computer, not done by the server

    given = media_worker.call(link, "next/", {})
    assert given["work"]["video"] == song["video"] and media_worker.call(link, "next/", {}) == {}  # given once
    sound = bytes(range(256)) * 10
    monkeypatch.setattr(media_worker, "SENT", 1000)

    def worker(command, **options):
        folder = media.Path(command[-1])
        (folder / "0.mp3").write_bytes(sound)
        (folder / "status.json").write_text(json.dumps({"state": "done", "step": "", "percent": 100, "items": [], "files": [{"size": len(sound)}], "error": ""}))
    with monkeypatch.context() as computer:
        computer.setattr(media_worker.subprocess, "Popen", worker)
        one = threading.Thread(target=media_worker.carry, args=(link, given))
        one.start()
        one.join(20)
    assert phone.get(at).json()["state"] == "done" and phone.get(f"{at}files/0/").content == sound
    assert not list((tmp_path / "computer").glob("own-*"))

    # Another key, a job nobody waits for, and an address outside the app are all refused.
    for key, path, code in (("x" * 43, "next/", 410), (made["key"], "00000000-0000-4000-8000-000000000000/", 404)):
        with pytest.raises(media_worker.urllib.error.HTTPError) as refused:
            media_worker.call({**link, "key": key}, path, {})
        assert refused.value.code == code
    for address in ("https://evil.example", "https://dukaflow.co.ke.evil.example", "http://api.dukaflow.co.ke"):
        assert not media_worker.APP.fullmatch(address)

    # One who no longer runs the business no longer gets its jobs, and the server does them again.
    Membership.objects.filter(organization=org, role="OWNER").update(status="SUSPENDED")
    with pytest.raises(media_worker.urllib.error.HTTPError):
        media_worker.call(link, "next/", {})
    assert phone.post(f"{BASE}fetch/", song, format="json").status_code == 201 and len(jobs) == 1
    Membership.objects.filter(organization=org).update(status="ACTIVE")
    assert owner.delete(f"{BASE}computer/").status_code == 204 and not DownloadComputer.objects.exists()


def test_only_the_platform_owners_computer_serves_other_businesses(cyber, jobs):  # noqa: F811
    from django.contrib.auth.models import User
    from rest_framework.test import APIClient

    from apps.tenancy.models import Membership, Organization, OrganizationSubscription
    _, phone, *_ = cyber
    other = User.objects.create_user("other-owner", password="Safe-pass-1848")
    org = Organization.objects.create(name="Other", slug="other-shop", owner=other)
    Membership.objects.create(user=other, organization=org, role="OWNER")
    OrganizationSubscription.objects.create(organization=org, status="ACTIVE")
    theirs = APIClient()
    theirs.force_login(other)
    ask = lambda key: APIClient().post("/api/programs/downloads/next/", {}, format="json", headers={"X-Downloads-Key": key})  # noqa: E731
    assert ask(theirs.post(f"{BASE}computer/").json()["key"]).status_code == 200
    assert phone.get(f"{BASE}computer/").json()["online"] is False
    User.objects.filter(pk=other.pk).update(is_superuser=True)
    key = theirs.post(f"{BASE}computer/").json()["key"]
    assert ask(key).status_code == 200
    assert phone.get(f"{BASE}computer/").json() == {"online": True, "computers": [], "may_link": False}
    made = phone.post(f"{BASE}look/", {"links": "https://youtu.be/dQw4w9WgXcQ"}, format="json").json()
    assert not jobs and ask(key).json()["id"] == made["id"]
