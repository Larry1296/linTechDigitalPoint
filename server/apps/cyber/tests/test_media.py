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
    assert "cookies" in media_worker.plain("ERROR: [youtube] x: Sign in to confirm you’re not a bot")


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
    old = time.time() - media.KEPT - 5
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
