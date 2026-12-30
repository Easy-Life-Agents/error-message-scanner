"""Does each piece of work in a process of its own, which can be lost without losing the rest.

A parser is a C program. A file written to do so can crash it, or keep it busy
where Python has no say, and only ending the process stops that.
"""

from __future__ import annotations

import multiprocessing
import os
import signal
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from typing import Any

try:
    import resource
except ImportError:  # error-scan: ok only Unix has it, and the memory limit is left out elsewhere
    resource = None

TOGETHER = 16
MAX_MEMORY = 3_000_000_000
TOO_SLOW = "too slow"
LOST = "lost"
SAFE_PATH = "PYTHONSAFEPATH"
_safe_path_lock = threading.Lock()
_safe_path_users = 0
_safe_path_before: str | None = None


@contextmanager
def only_installed_code() -> Iterator[None]:
    """Keeps the folder being scanned off the import path of the processes started here.

    Where they are not copies of this one, they start with `python -c`, which
    would run a `multiprocessing` folder found there.
    """
    global _safe_path_users, _safe_path_before
    with _safe_path_lock:
        if not _safe_path_users:
            _safe_path_before = os.environ.get(SAFE_PATH)
            os.environ[SAFE_PATH] = "1"
        _safe_path_users += 1
    try:
        yield
    finally:
        with _safe_path_lock:
            _safe_path_users -= 1
            if not _safe_path_users:
                os.environ.pop(SAFE_PATH, None)
                if _safe_path_before is not None:
                    os.environ[SAFE_PATH] = _safe_path_before


@dataclass
class _Worker:
    process: Any
    pipe: Connection
    ready: bool = False
    # The places in the list of jobs that it was given and has not answered yet.
    doing: deque[int] = field(default_factory=deque)


def _limit(kind: int, most: int) -> None:
    hard = resource.getrlimit(kind)[1]
    resource.setrlimit(kind, (most if hard == resource.RLIM_INFINITY else min(most, hard), hard))


def _work(pipe: Connection, others: list[Connection], do: Callable, seconds: float) -> None:
    for other in others:
        # A copy of this end would keep the other workers waiting after the scan itself was ended.
        other.close()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    timed = hasattr(signal, "setitimer")
    if timed:
        # Left to the system, this signal ends the process, also inside a parser.
        signal.signal(signal.SIGPROF, signal.SIG_DFL)
    if resource is not None:
        _limit(resource.RLIMIT_CORE, 0)
        if sys.platform == "linux":
            _limit(resource.RLIMIT_AS, MAX_MEMORY)
    pipe.send(None)
    while True:
        try:
            jobs = pipe.recv()
        except EOFError:  # error-scan: ok the scan has ended, and this process ends with it
            return
        for job in jobs:
            if timed:
                signal.setitimer(signal.ITIMER_PROF, seconds)
            done = do(job)
            if timed:
                signal.setitimer(signal.ITIMER_PROF, 0)
            pipe.send(done)


def _context() -> Any:
    # A copy of this process starts at once, and is only safe to make while nothing else runs in it.
    copies = sys.platform == "linux" and threading.active_count() == 1
    return multiprocessing.get_context("fork" if copies else None)


def run(
    do: Callable, jobs: list, count: int, seconds: float, lost: Callable[[Any, str], Any]
) -> Iterator[Any]:
    """Gives `do(job)` for each job, in order. A job that ends its process gives `lost(job, why)`.

    When no process can be started, the work is done in this one.
    """
    context = _context()
    copies = context.get_start_method() == "fork"
    waiting = deque(range(len(jobs)))
    done: dict[int, Any] = {}
    workers: list[_Worker] = []
    can_start = True

    def start() -> None:
        nonlocal can_start
        mine, theirs = context.Pipe()
        others = [mine, *(w.pipe for w in workers)] if copies else []
        process = context.Process(target=_work, args=(theirs, others, do, seconds), daemon=True)
        try:
            process.start()
        except OSError:  # error-scan: ok the work is then done here
            can_start = False
            mine.close()
        else:
            workers.append(_Worker(process, mine))
        theirs.close()

    def hand_out(worker: _Worker) -> None:
        if worker.ready and not worker.doing and waiting:
            worker.doing.extend(waiting.popleft() for _ in range(min(TOGETHER, len(waiting))))
            try:
                worker.pipe.send([jobs[place] for place in worker.doing])
            except OSError:  # error-scan: ok it has ended, which is noticed when its answer is read
                return

    def give_up(worker: _Worker) -> None:
        """Names the job a process ended on, and leaves the others it had to the next one."""
        nonlocal can_start
        worker.process.join()
        workers.remove(worker)
        worker.pipe.close()
        if not worker.ready:
            can_start = False
        if worker.doing:
            slow = hasattr(signal, "SIGPROF") and worker.process.exitcode == -signal.SIGPROF
            place = worker.doing.popleft()
            done[place] = lost(jobs[place], TOO_SLOW if slow else LOST)
            waiting.extendleft(reversed(worker.doing))

    try:
        with only_installed_code():
            following = 0
            while following < len(jobs):
                while can_start and len(workers) < min(count, len(waiting)):
                    start()
                if not workers:
                    # Nothing is being done, so what is left has no process to do it.
                    done.update((place, do(jobs[place])) for place in waiting)
                    waiting.clear()
                for pipe in wait([w.pipe for w in workers]) if workers else ():
                    worker = next(w for w in workers if w.pipe is pipe)
                    try:
                        answer = pipe.recv()
                    except (EOFError, OSError):  # error-scan: ok give_up says which job it ended on
                        give_up(worker)
                        continue
                    if worker.ready:
                        done[worker.doing.popleft()] = answer
                    worker.ready = True
                    hand_out(worker)
                while following in done:
                    yield done.pop(following)
                    following += 1
    finally:
        for worker in workers:
            worker.process.kill()
            worker.process.join()
            worker.pipe.close()
