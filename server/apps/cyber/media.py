"""YouTube songs and videos downloaded at the cyber desk, as MP3 or MP4 (2026-12-16, owner: paste links, choose the
format, number the files, split a mixtape into its songs, and save them in a folder chosen on this computer).

Every job is a folder in the server's temporary space with a process of its own (media_worker.py). Nothing is kept: the
page fetches the files, saves them on the person's computer and deletes the job; whatever is left goes after two hours.
Only YouTube addresses are ever fetched: the video and list ids are read out of the link and the address is built anew.

YouTube refuses our server, so a job goes to a linked computer whenever one is running (2026-12-18, owner: once the
administrator has set up their computer, phones and every other device must download by themselves). The program there
(media_worker.py) asks for work every few seconds, downloads through its own line and sends the files back here in
pieces; the page that asked notices no difference. Without such a computer the server tries by itself.
"""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import UUID, uuid4

from django.db.models import Q
from django.http import Http404, HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.parsers import BaseParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import HasLinTechPermission
from apps.tenancy.context import organization_id
from apps.tenancy.models import DownloadComputer
from apps.tenancy.permissions import membership_for

from .media_worker import ABANDONED, MOST_LINKS, PIECE, SENT, read, read_links, status, sweep

ROOT = Path(os.environ.get("MEDIA_DOWNLOADS_DIR") or Path(tempfile.gettempdir()) / "lintech-downloads")
WORKER = Path(__file__).with_name("media_worker.py")
ROOM = 1024 ** 3  # free space that must be left before another download starts
MOST_JOBS = 4
AWAKE = 45  # seconds since a linked computer last asked for work before it counts as off


def sign_of(computer):
    return ROOT / "computers" / computer.pk.hex


def awake(computer):
    try:
        return time.time() - sign_of(computer).stat().st_mtime < AWAKE
    except FileNotFoundError:
        return False


def computer_for(organization):
    """The running computer that downloads for this business: its own first, else the platform owner's."""
    known = DownloadComputer.objects.select_related("user").filter(Q(organization_id=organization) | Q(everyone=True))
    ready = [computer for computer in known if awake(computer) and computer.allowed()]
    return min(ready, key=lambda computer: computer.organization_id != organization, default=None)


def told(folder):
    """How far the job is; one that went quiet on a linked computer says so, not that the server stopped."""
    data = status(folder)
    if data["state"] == "failed" and read(folder)["state"] != "failed" and any((folder / sign).exists() for sign in ("wanted", "taken")):
        data["error"] = "The computer that downloads for you stopped answering. Check that it is on and has internet, then try again."
    return data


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
    job = Response({"id": str(UUID(folder.name.rsplit("-", 1)[1]))}, status=201)  # as its address takes it, with dashes
    computer = computer_for(organization_id())
    if computer:
        (folder / "wanted").write_text(computer.pk.hex)
        return job
    # Only what the worker needs: never the database password or the app's other secrets.
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR", "LD_LIBRARY_PATH") or k.startswith(("YTDLP_", "SSL_"))}
    subprocess.Popen([sys.executable, str(WORKER), str(folder)], start_new_session=True, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return job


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
    throttle_classes = []  # the page asks how far it is all along: a film on a slow line would pass the hourly limit

    def get(self, request, job):
        return Response(told(mine(request, job)))

    def delete(self, request, job):
        shutil.rmtree(mine(request, job), ignore_errors=True)  # the worker sees it gone and stops
        return Response(status=204)


class ComputerView(MediaView):
    """The computers that download for this business's devices: whether one is running, linking this one, and stopping."""

    def links(self, request):
        return DownloadComputer.objects.filter(Q(organization_id=organization_id()) | Q(everyone=True, user=request.user))

    def may_link(self, request):
        return membership_for(request.user).role in ("OWNER", "ADMIN")

    def get(self, request):
        return Response({"online": computer_for(organization_id()) is not None, "computers": [str(pk) for pk in self.links(request).values_list("pk", flat=True)],
                         "may_link": self.may_link(request)})

    def check(self, request):
        if not self.may_link(request):
            raise PermissionDenied("Only the owner or an administrator of the business can do this.")

    def post(self, request):
        self.check(request)
        key = secrets.token_urlsafe(32)
        computer = DownloadComputer.objects.create(organization_id=organization_id(), user=request.user, everyone=request.user.is_superuser,
                                                   key_hash=hashlib.sha256(key.encode()).hexdigest())
        return Response({"id": str(computer.pk), "key": key}, status=201)

    def delete(self, request):
        self.check(request)
        self.links(request).delete()
        return Response(status=204)


class LinkedView(APIView):
    """What the program on a linked computer asks and sends. It is not signed in: its key says which computer it is."""
    permission_classes = []
    authentication_classes = []
    throttle_classes = []  # it asks every few seconds, and the key is too long to guess

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        key = request.headers.get("X-Downloads-Key") or ""
        self.computer = DownloadComputer.objects.select_related("user").filter(key_hash=hashlib.sha256(key.encode()).hexdigest()).first()
        if not self.computer or not self.computer.allowed():
            raise Unlinked()

    def folder(self, job):
        """The job's folder, only for the computer that took it, and only while somebody still waits for it."""
        for folder in ROOT.glob(f"*-{job.hex}"):
            try:
                if (folder / "taken").read_text() != self.computer.pk.hex:
                    break
                if time.time() - (folder / "seen").stat().st_mtime > ABANDONED:
                    shutil.rmtree(folder, ignore_errors=True)
                    break
                (folder / "beat").touch()
                return folder
            except FileNotFoundError:
                break
        raise Http404("Nobody waits for this one any more.")


class Unlinked(APIException):
    status_code = 410  # the program forgets its key
    default_detail = "This computer no longer downloads for other devices."


class NextView(LinkedView):
    def post(self, request):
        sign = sign_of(self.computer)
        sign.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        sign.touch()
        for wanted in ROOT.glob("*-*/wanted"):
            folder = wanted.parent
            try:
                if wanted.read_text() != self.computer.pk.hex:
                    continue
                (folder / "beat").touch()
                work = json.loads((folder / "job.json").read_text())
                wanted.rename(folder / "taken")  # only one request can do this, so a job is given once
            except FileNotFoundError:
                continue
            return Response({"id": str(UUID(folder.name.rsplit("-", 1)[1])), "work": work})
        return Response({})


class FileInput(serializers.Serializer):
    size = serializers.IntegerField(min_value=1)


class StatusInput(serializers.Serializer):
    state = serializers.ChoiceField(choices=["waiting", "working", "done", "failed"])
    step = serializers.CharField(max_length=200, allow_blank=True)
    percent = serializers.IntegerField(min_value=0, max_value=100)
    items = serializers.ListField(child=serializers.DictField(), max_length=MOST_LINKS)
    files = FileInput(many=True, max_length=200)
    error = serializers.CharField(max_length=500, allow_blank=True)


class ProgressView(LinkedView):
    def post(self, request, job):
        folder = self.folder(job)
        form = StatusInput(data=request.data)
        form.is_valid(raise_exception=True)
        now = form.validated_data
        if now["state"] == "done":
            kind = json.loads((folder / "job.json").read_text()).get("format")
            for number, file in enumerate(now["files"]):
                path = folder / f"{number}.{kind}"
                if not path.exists() or path.stat().st_size != file["size"]:
                    raise ValidationError("A file did not arrive whole.")
        part = folder / "status.part"
        part.write_text(json.dumps(now))
        part.replace(folder / "status.json")
        return Response({})


class Bytes(BaseParser):
    media_type = "application/octet-stream"

    def parse(self, stream, media_type=None, parser_context=None):
        return stream.read(SENT + 1)


class ArrivingView(LinkedView):
    """One piece of a file a linked computer made, from ``from`` on. Sending the same piece twice does no harm."""
    parser_classes = [Bytes]

    def put(self, request, job, number):
        folder = self.folder(job)
        kind = json.loads((folder / "job.json").read_text()).get("format")
        at, piece = request.query_params.get("from") or "0", request.data
        if not kind or number >= 200 or not at.isdigit() or not isinstance(piece, bytes) or not 0 < len(piece) <= SENT:
            raise ValidationError("Not a piece of a file.")
        if shutil.disk_usage(folder).free < ROOM // 4:
            raise ValidationError("The server has no room for this file right now.")
        path = folder / f"{number}.{kind}"
        path.touch()
        with path.open("r+b") as file:
            if int(at) > file.seek(0, os.SEEK_END):
                raise ValidationError("A piece before this one is missing.")
            file.seek(int(at))
            file.write(piece)
            file.truncate()
        return Response({})


class HelperView(APIView):
    """The downloads program for the person's own computer: media_worker.py itself. It holds nothing private, and it is
    fetched from a terminal, which is not signed in."""
    permission_classes = []
    authentication_classes = []

    def get(self, request):
        return HttpResponse(WORKER.read_bytes(), content_type="text/x-python; charset=utf-8")


class FileView(MediaView):
    """One piece of a finished file, from ``from`` on."""
    throttle_classes = []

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
