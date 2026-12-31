"""Fixtures for tests against a real server, so that a change to what it accepts or returns shows up here.

They need the server installed, PostgreSQL and memcached (127.0.0.1:11211), and are skipped without:

    PUFFERBLOW_PYTHON             a Python that can ``import pufferblow``
    PUFFERBLOW_TEST_DATABASE_URI  e.g. postgresql://postgres:postgres@127.0.0.1:5432/postgres
                                  (its user must be able to create databases)
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
import requests


@dataclass
class Server:
    url: str
    owner_token: str

    def post(self, path: str, **body) -> dict:
        response = requests.post(f"{self.url}{path}", json={"auth_token": self.owner_token, **body}, timeout=30)
        assert response.ok, response.text
        return response.json()

    def create_bot(self, scopes: tuple[str, ...] = ("send_messages",)) -> str:
        """A new bot's token."""
        return self.post("/api/v1/bots", name=f"bot-{uuid4().hex[:8]}", scopes=list(scopes))["token"]

    def create_channel(self) -> str:
        name = f"room-{uuid4().hex[:8]}"
        return self.post("/api/v1/channels/create/", channel_name=name)["channel_data"]["channel_id"]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _database(server_uri: str, statement: str) -> None:
    subprocess.run(["psql", server_uri, "-qc", statement], check=True, capture_output=True)


@pytest.fixture(scope="session")
def server(tmp_path_factory) -> Server:
    python = os.environ.get("PUFFERBLOW_PYTHON")
    server_uri = os.environ.get("PUFFERBLOW_TEST_DATABASE_URI")
    if not python or not server_uri:
        pytest.skip("live tests need PUFFERBLOW_PYTHON and PUFFERBLOW_TEST_DATABASE_URI")

    home = tmp_path_factory.mktemp("pufferblow-home")
    name = f"sdk_live_{uuid4().hex[:8]}"
    _database(server_uri, f"CREATE DATABASE {name}")
    port = _free_port()
    log = home / "server.log"
    with log.open("w") as output:
        process = subprocess.Popen(
            [python, str(Path(__file__).with_name("server.py")), urlsplit(server_uri)._replace(path=f"/{name}").geturl(), str(port)],
            cwd=home,
            env={**os.environ, "PUFFERBLOW_HOME": str(home)},
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                if requests.get(f"{url}/api/v1/info", timeout=2).ok:
                    break
            except requests.ConnectionError:
                pass
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail(f"the server did not start:\n{log.read_text()[-3000:]}")
            time.sleep(0.2)
        signed_in = requests.post(
            f"{url}/api/v1/users/signin", json={"username": "owner", "password": "owner-password-1"}, timeout=30
        )
        yield Server(url, signed_in.json()["auth_token"])
    finally:
        process.terminate()
        process.wait(timeout=30)
        _database(server_uri, f"DROP DATABASE {name} WITH (FORCE)")
