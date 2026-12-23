"""A worker that hangs ends itself. Tried in a process of its own, because it really ends."""

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).parents[2]
PROGRAM = """
import asyncio, re
from app.core.watchdog import end_if_frozen

async def main():
    job = asyncio.create_task(end_if_frozen(after_s=1))
    await asyncio.sleep(0.1)
    await {work}
    job.cancel()
    await asyncio.sleep(1.5)
    print("reached the end")

asyncio.run(main())
"""


def outcome_of(work: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", PROGRAM.format(work=work)],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_a_worker_that_a_text_has_brought_to_a_standstill_ends_itself() -> None:
    secret = "a" * 40
    done = outcome_of(f"asyncio.to_thread(re.fullmatch, '(a+)+b', '{secret}')")
    assert done.returncode == 1
    assert not done.stdout
    assert "Timeout" in done.stderr
    assert secret not in done.stderr  # the log shows where it hung, not in which text


def test_a_worker_that_only_waits_is_left_alone() -> None:
    done = outcome_of("asyncio.sleep(2)")
    assert (done.returncode, done.stdout.strip()) == (0, "reached the end")
