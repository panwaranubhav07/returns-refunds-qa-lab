"""Isolated Playwright browser test harness with disposable SQLite DBs and ephemeral ports."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest


@dataclass(frozen=True)
class ServerHandle:
    base_url: str
    port: int
    db_path: Path


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _running_seeded_server(db_path: Path) -> Iterator[ServerHandle]:
    seed_proc = subprocess.run(
        [sys.executable, "-m", "app.seed", "--db", str(db_path), "--fresh"],
        capture_output=True,
        text=True,
        check=False,
    )
    if seed_proc.returncode != 0:
        raise RuntimeError(
            f"Seed failed (exit {seed_proc.returncode}):\n"
            f"stdout: {seed_proc.stdout}\nstderr: {seed_proc.stderr}"
        )

    port = _find_free_port()
    env = {**os.environ, "RETURNS_LAB_DB": str(db_path)}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 12.0
    last_error = ""
    try:
        while time.monotonic() < deadline:
            exit_code = proc.poll()
            if exit_code is not None:
                logs = proc.stdout.read() if proc.stdout else ""
                raise RuntimeError(
                    f"Uvicorn exited early with code {exit_code} on port {port}:\n{logs}"
                )
            try:
                resp = httpx.get(f"{base_url}/health", timeout=1.0)
                if resp.status_code == 200 and resp.json().get("status") == "ok":
                    break
                last_error = f"HTTP {resp.status_code}: {resp.text}"
            except Exception as exc:
                last_error = str(exc)
            time.sleep(0.15)
        else:
            proc.terminate()
            try:
                logs, _ = proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                logs, _ = proc.communicate()
            raise RuntimeError(
                f"Server on {base_url} did not pass /health within 12s ({last_error}).\n{logs}"
            )

        yield ServerHandle(base_url=base_url, port=port, db_path=db_path)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()


@pytest.fixture(scope="module")
def readonly_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ServerHandle]:
    """Module-scoped disposable server for read-only browser assertions."""
    db_file = tmp_path_factory.mktemp("browser_readonly") / "readonly.db"
    with _running_seeded_server(db_file) as handle:
        yield handle


@pytest.fixture
def isolated_server(tmp_path: Path) -> Iterator[ServerHandle]:
    """Per-test disposable server with an independent SQLite database for mutating flows."""
    db_file = tmp_path / "isolated_browser.db"
    with _running_seeded_server(db_file) as handle:
        yield handle
