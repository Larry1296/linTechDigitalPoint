"""YouTube and Facebook songs and videos downloaded at the cyber desk, as MP3 or MP4 (2026-12-16, owner).

Every computer does its own downloading, through its own internet line (2026-12-18, owner: DukaFlow is for many
businesses, so each uses its own computer, never ours or another's): YouTube refuses servers anyway. The page talks to a
small program on the computer it is open on (media_worker.py), set up there once. The server only gives that program
and what sets it up on Windows. Both are fetched from a terminal, which is not signed in, and hold nothing private.
"""
from pathlib import Path

from django.http import HttpResponse
from rest_framework.views import APIView

HERE = Path(__file__).parent


class ProgramView(APIView):
    permission_classes = []
    authentication_classes = []

    def get(self, request):
        return HttpResponse((HERE / "media_worker.py").read_bytes(), content_type="text/x-python; charset=utf-8")


class WindowsSetupView(APIView):
    permission_classes = []
    authentication_classes = []

    def get(self, request):
        host = request.get_host()  # one of ALLOWED_HOSTS, or Django has refused it already
        scheme = "http" if host.split(":")[0] in ("localhost", "127.0.0.1") else "https"
        text = (HERE / "media_windows.ps1").read_text(encoding="ascii").replace("{program}", f"{scheme}://{host}/api/programs/dukaflow-downloads.py")
        return HttpResponse(text, content_type="text/plain; charset=utf-8")
