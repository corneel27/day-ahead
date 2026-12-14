"""Watch real filesystem events without starting the scheduler or web server."""

import os
import selectors
import shutil
import subprocess
from pathlib import Path

import pytest

WATCHDOG = Path(__file__).resolve().parents[1] / "dao/run/watchdog.sh"


@pytest.mark.skipif(shutil.which("inotifywait") is None, reason="inotify-tools is required")
@pytest.mark.parametrize("name", [f"{stem}.{suffix}" for stem in ("options", "secrets") for suffix in ("json", "yaml", "yml")])
@pytest.mark.parametrize("atomic", [False, True], ids=["write", "replace"])
@pytest.mark.parametrize("linked", [False, True], ids=["regular", "symlink"])
def test_configuration_events_trigger_watchdog(tmp_path, name, atomic, linked):
    data = tmp_path / "dao.data"
    data.mkdir()
    target = data / name
    if linked:
        target = tmp_path / "linked[config]" / f"my-{name}"
        target.parent.mkdir()
        (data / name).symlink_to(target)
    target.write_text("old")
    # Remove quiet mode only in the harness to synchronize on inotify's ready
    # message, rather than guessing how long installing the watch will take.
    script = '''
source "$1"
inotifywait() { exec inotifywait "${@:2}"; }
start_inotify
trap 'kill "$INOTIFY_PID" 2>/dev/null' EXIT
wait "$INOTIFY_PID"
'''
    process = subprocess.Popen(
        ["bash", "-c", script, "watchdog-test", str(WATCHDOG)],
        env=dict(os.environ, DAO_DATA_DIR=str(data)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stderr, selectors.EVENT_READ)
            # Read stderr one byte at a time so TextIO buffering cannot hide
            # the second line from the readiness selector.
            ready = b""
            while b"Watches established." not in ready:
                assert selector.select(timeout=5), "filesystem watcher did not become ready"
                chunk = os.read(process.stderr.fileno(), 1)
                assert chunk, "filesystem watcher exited before becoming ready"
                ready += chunk
        (data / "unrelated.yaml").write_text("ignore")
        if linked:
            (target.parent / name).write_text("ignore")
        assert process.poll() is None
        if atomic:
            temporary = target.parent / "temporary"
            temporary.write_text("new")
            temporary.replace(target)
        else:
            target.write_text("new")
        stdout, stderr = process.communicate(timeout=5)
        assert process.returncode == 0, stderr
        assert target.name in stdout
    finally:
        if process.poll() is None:
            process.terminate()
            process.communicate(timeout=5)
