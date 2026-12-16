"""YouTube songs and videos downloaded at the cyber desk, as MP3 or MP4 (2026-12-16, owner: paste links, choose the
format, number the files, split a mixtape into its songs, and save them in a folder chosen on this computer).

Every job is a folder in the server's temporary space with a process of its own (media_worker.py). Nothing is kept: the
page fetches the files, saves them on the person's computer and deletes the job; whatever is left goes after two hours.
Only YouTube addresses are ever fetched: the video and list ids are read out of the link and the address is built anew.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from django.http import Http404, HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasLinTechPermission
from apps.tenancy.context import organization_id

from .media_worker import MOST_LINKS, PIECE, read, read_links, status, sweep

ROOT = Path(os.environ.get("MEDIA_DOWNLOADS_DIR") or Path(tempfile.gettempdir()) / "lintech-downloads")
WORKER = Path(__file__).with_name("media_worker.py")
ROOM = 1024 ** 3  # free space that must be left before another download starts
MOST_JOBS = 4

def start(request, work):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    sweep(ROOT)
    mine = [f for f in ROOT.glob(f"{organization_id()}-*") if read(f)["state"] in ("waiting", "working") and status(f)["state"] != "failed"]
    if len(mine) >= MOST_JOBS:
        raise ValidationError("Other downloads of this business are still running. Wait for one to finish, then try again.")
    if work["kind"] == "fetch" and shutil.disk_usage(ROOT).free < ROOM:
        raise ValidationError("The server has no room for another download right now. Try again in a little while.")
    folder = ROOT / f"{organization_id()}-{request.user.pk}-{uuid4().hex}"
    folder.mkdir(mode=0o700)
    (folder / "job.json").write_text(json.dumps(work))
    for sign in ("seen", "beat"):
        (folder / sign).touch()
    # Only what the worker needs: never the database password or the app's other secrets.
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR", "LD_LIBRARY_PATH") or k.startswith(("YTDLP_", "SSL_"))}
    subprocess.Popen([sys.executable, str(WORKER), str(folder)], start_new_session=True, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return Response({"id": str(UUID(folder.name.rsplit("-", 1)[1]))}, status=201)  # as its address takes it, with dashes


def mine(request, job):
    """The job's folder, only for the person who started it, in the business they started it in."""
    folder = ROOT / f"{organization_id()}-{request.user.pk}-{job.hex}"
    try:
        (folder / "job.json").stat()
        (folder / "seen").touch()
    except FileNotFoundError:
        raise Http404("This download is no longer on the server. Start it again.")
    return folder


class LookInput(serializers.Serializer):
    links = serializers.CharField(max_length=20000)


class TrackInput(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    artist = serializers.CharField(max_length=200, allow_blank=True, default="")
    start = serializers.FloatField(min_value=0)
    end = serializers.FloatField(min_value=0)

    def validate(self, data):
        if data["end"] <= data["start"]:
            raise serializers.ValidationError(f"“{data['title']}” ends before it starts.")
        return data


class FetchInput(serializers.Serializer):
    video = serializers.RegexField(r"^[\w-]{11}$")
    format = serializers.ChoiceField(choices=["mp3", "mp4"])
    title = serializers.CharField(max_length=200)
    artist = serializers.CharField(max_length=200, allow_blank=True, default="")
    tracks = TrackInput(many=True, required=False, default=list, max_length=200)  # the songs to cut a mixtape into; none keeps it whole


class MediaView(APIView):
    permission_classes = [HasLinTechPermission]
    permission_required = "cyber.add_cyberjob"


class LookView(MediaView):
    """What the pasted links are: songs, mixtapes with their songs, or playlists."""

    def post(self, request):
        form = LookInput(data=request.data)
        form.is_valid(raise_exception=True)
        links, wrong = read_links(form.validated_data["links"])
        if not links:
            raise ValidationError("No YouTube link in that. Paste links such as https://youtu.be/… or https://www.youtube.com/watch?v=…")
        if len(links) > MOST_LINKS:
            raise ValidationError(f"That is {len(links)} links. Paste {MOST_LINKS} or fewer at a time.")
        response = start(request, {"kind": "look", "links": links})
        response.data["wrong"] = wrong
        return response


class FetchView(MediaView):
    def post(self, request):
        form = FetchInput(data=request.data)
        form.is_valid(raise_exception=True)
        return start(request, {"kind": "fetch", **form.validated_data})


class JobView(MediaView):
    def get(self, request, job):
        return Response(status(mine(request, job)))

    def delete(self, request, job):
        shutil.rmtree(mine(request, job), ignore_errors=True)  # the worker sees it gone and stops
        return Response(status=204)


class HelperView(APIView):
    """The downloads program for the person's own computer: media_worker.py itself. It holds nothing private, and it is
    fetched from a terminal, which is not signed in."""
    permission_classes = []
    authentication_classes = []

    def get(self, request):
        return HttpResponse(WORKER.read_bytes(), content_type="text/x-python; charset=utf-8")


class FileView(MediaView):
    """One piece of a finished file, from ``from`` on."""

    def get(self, request, job, number):
        folder = mine(request, job)
        kind = json.loads((folder / "job.json").read_text()).get("format")
        path = folder / f"{number}.{kind}"
        if number >= len(read(folder)["files"]) or not path.exists():
            raise Http404("That file is not ready.")
        try:
            at = max(int(request.query_params.get("from") or 0), 0)
        except ValueError:
            raise ValidationError("Not a place in the file.")
        with path.open("rb") as file:
            file.seek(at)
            response = HttpResponse(file.read(PIECE), content_type="application/octet-stream")
        response["Cache-Control"] = "private, no-store"
        return response
