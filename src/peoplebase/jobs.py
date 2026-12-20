"""Work the app does by itself, such as erasing deleted contacts.

Every run is recorded in a small file in the data folder, so that the admin page still shows it after a restart.
"""

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .store import TIMEZONE

KEPT_RUNS = 50

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Job:
    name: str
    title: str  # texts for `t`
    description: str
    schedule: str
    work: Callable[[], dict]  # returns what happened, to be stored as JSON
    summary: Callable[[dict], str] = lambda result: ""
    next_time: Callable[[datetime], datetime] | None = None


def next_three(now: datetime) -> datetime:
    """The next three o'clock at night."""
    now = now.astimezone(TIMEZONE)
    three = now.replace(hour=3, minute=0, second=0, microsecond=0)
    return three if three > now else three + timedelta(days=1)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Jobs:
    def __init__(self, folder: Path, jobs: list[Job]):
        self.file = folder / "jobs.json"
        self.jobs = {job.name: job for job in jobs}
        self._lock = threading.Lock()
        self._running: dict[str, dict] = {}

    def running(self, name: str) -> dict | None:
        return self._running.get(name)

    def finished(self) -> list[dict]:
        """The last runs, the newest first."""
        try:
            return json.loads(self.file.read_text())
        except FileNotFoundError:
            return []
        except ValueError:
            log.exception("%s can't be read, the runs so far are forgotten", self.file)
            return []

    def run(self, name: str, trigger: str) -> dict | None:
        """Runs the job now and waits for it. Nothing, if it is already running."""
        run = self._begin(name, trigger)
        return run and self._work(run)

    def start(self, name: str, trigger: str = "hand") -> bool:
        """Runs the job in the background. False if it is already running."""
        run = self._begin(name, trigger)
        if run:
            threading.Thread(target=self._work, args=(run,), daemon=True).start()
        return bool(run)

    def _begin(self, name: str, trigger: str) -> dict | None:
        with self._lock:
            if name in self._running:
                return None
            run = self._running[name] = {"job": name, "trigger": trigger, "started": _now()}
            return run

    def _work(self, run: dict) -> dict:
        try:
            run["result"] = self.jobs[run["job"]].work()
        except Exception as error:
            log.exception("The job %s failed", run["job"])
            run["error"] = type(error).__name__  # the message may contain data of somebody
        run["finished"] = _now()
        with self._lock:
            try:
                kept = [run, *self.finished()][:KEPT_RUNS]
                temporary = self.file.with_suffix(".tmp")
                temporary.write_text(json.dumps(kept, indent=1))
                temporary.replace(self.file)
            finally:
                del self._running[run["job"]]
        return run
