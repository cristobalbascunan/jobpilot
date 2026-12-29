"""What only the desktop app needs from Windows: settings, the credential store, CV files, the daily task."""

import json
import logging
import msvcrt
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import keyring

from app.catalog import get_catalog, plain
from app.core.config import get_settings

log = logging.getLogger("jobpilot")
BACKEND = Path(__file__).resolve().parent.parent
SERVICE = "JobPilot"
SECRETS = ("infojobs_client_id", "infojobs_client_secret", "openai_api_key")
TASK = "JobPilot daily search"
IS_CV = re.compile(r"(?<![a-z])(?:cv|resume|curriculum)(?![a-z])")


class LocalSettings:
    def __init__(self, folder: Path):
        self.folder = folder
        self.file = folder / "settings.json"

    def read(self) -> dict:
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            saved = {}
        return {"cv_folder": "", "openai_model": ""} | saved

    def write(self, **changes) -> None:
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.read() | changes, indent=2), encoding="utf-8")
        temporary.replace(self.file)

    def apply(self) -> None:
        """Hand the stored values to the rest of the app through its normal settings."""
        for name in SECRETS:
            os.environ[name.upper()] = keyring.get_password(SERVICE, name) or ""
        os.environ["OPENAI_MODEL"] = self.read()["openai_model"]
        get_settings.cache_clear()

    def cvs(self) -> list[Path]:
        folder = self.read()["cv_folder"]
        if not folder or not Path(folder).is_dir():
            return []
        root = Path(folder)
        found = [*root.glob("*.pdf"), *root.glob("*/*.pdf")]
        return sorted(path for path in found if IS_CV.search(plain(path.stem)))


def save_secret(name: str, value: str) -> None:
    assert name in SECRETS
    if value:
        keyring.set_password(SERVICE, name, value)
    elif keyring.get_password(SERVICE, name):
        keyring.delete_password(SERVICE, name)


def suggest_cv(cvs: list[Path], category: str, language: str) -> Path | None:
    """The CV in the ad's language (a name ending in -ES or -EN), then an ATS one, then one for the role."""
    role = get_catalog().roles.get(category)
    words = set(re.findall(r"[a-z]{2,}", plain(f"{role.name} {role.key}"))) if role else set()

    def rank(path: Path) -> tuple[bool, bool, int]:
        parts = re.findall(r"[a-z]+", plain(path.stem))
        return parts[-1:] == [language], "ats" in parts, len(words & set(parts))

    return max(cvs, key=rank, default=None)


@contextmanager
def single_collection(folder: Path):
    """Yield False when another JobPilot process (the window or the daily task) is already searching."""
    with open(folder / "collect.lock", "a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _quote(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def daily_task_enabled() -> bool:
    # Starting PowerShell takes seconds, and Settings asks for this every time it opens.
    query = ["schtasks.exe", "/query", "/tn", TASK]
    return (
        subprocess.run(query, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0
    )


def set_daily_task(enabled: bool) -> None:
    if not enabled:
        if daily_task_enabled():
            _powershell(f"Unregister-ScheduledTask -TaskName {_quote(TASK)} -Confirm:$false")
        return
    pythonw = Path(sys.prefix) / "Scripts" / "pythonw.exe"
    result = _powershell(
        "$ErrorActionPreference='Stop';"
        f"$a=New-ScheduledTaskAction -Execute {_quote(pythonw)} -Argument '-m app.desktop --background' "
        f"-WorkingDirectory {_quote(BACKEND)};"
        "$t=New-ScheduledTaskTrigger -Daily -At 9am;"
        "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit (New-TimeSpan -Minutes 30);"
        f"Register-ScheduledTask -TaskName {_quote(TASK)} -Action $a "
        "-Trigger $t -Settings $s -Force | Out-Null"
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:300] or "Windows refused the scheduled task")


def notify(title: str, message: str) -> None:
    """A Windows notification. Only pass text written by JobPilot, never text from a job ad."""
    app = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
    result = _powershell(
        "$ErrorActionPreference='Stop';"
        "[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
        "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02');"
        "$n=$x.GetElementsByTagName('text');"
        f"[void]$n.Item(0).AppendChild($x.CreateTextNode({_quote(title)}));"
        f"[void]$n.Item(1).AppendChild($x.CreateTextNode({_quote(message)}));"
        "$t=[Windows.UI.Notifications.ToastNotification]::new($x);"
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier({_quote(app)}).Show($t)"
    )
    if result.returncode:
        log.warning("notification failed: %s", result.stderr.strip()[:300])
