"""Storage: what is sent, and how each reply from the instance is turned into a result or an exception."""

from __future__ import annotations

import pytest

import pypufferblow.storage as module
from pypufferblow.exceptions import BadAuthToken, FileNotFound, NotAnAdminOrServerOwner, ServerError
from pypufferblow.models.route_model import Route
from pypufferblow.storage import Storage, StorageOptions

BASE = "https://chat.example.org"


class Reply:
    def __init__(self, status: int = 200, body: dict | None = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body or {}, text

    def json(self) -> dict:
        return self._body


@pytest.fixture
def sdk(monkeypatch):
    calls: list[dict] = []
    state = {"reply": Reply()}

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return state["reply"]

    monkeypatch.setattr(module.requests, "post", post)
    storage = Storage(StorageOptions(auth_token="secret-token", instance=BASE))
    for name in ("UPLOAD", "LIST_FILES", "DELETE_FILE", "FILE_INFO", "CLEANUP_ORPHANED"):
        route = getattr(Storage, f"{name}_API_ROUTE")
        setattr(storage, f"{name}_API_ROUTE", Route(BASE + route.api_route, route.methods))
    return storage, calls, state


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "pic.png"
    path.write_bytes(b"png")
    return str(path)


def test_upload_sends_the_file_token_and_directory(sdk, picture):
    storage, calls, state = sdk
    state["reply"] = Reply(201, {"url": "/storage/abc"})

    assert storage.upload_file(picture, directory="avatars") == "/storage/abc"
    assert calls[0]["data"] == {"directory": "avatars"}
    assert calls[0]["params"] == {"auth_token": "secret-token"}
    assert calls[0]["url"] == BASE + "/api/v1/storage/upload"


def test_upload_rejects_an_unknown_directory_and_a_missing_file_before_asking(sdk, tmp_path):
    storage, calls, _ = sdk
    with pytest.raises(ValueError, match="Invalid directory"):
        storage.upload_file("whatever", directory="etc")
    with pytest.raises(Exception, match="Could not open file"):
        storage.upload_file(str(tmp_path / "missing.png"))
    assert calls == []


@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)])
def test_upload_error_mapping(sdk, picture, status, error):
    storage, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(error):
        storage.upload_file(picture)


@pytest.mark.parametrize("status", [401, 404, 413, 422])
def test_an_unnamed_failure_is_never_returned_as_a_missing_url(sdk, picture, status):
    storage, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(ServerError, match=str(status)):
        storage.upload_file(picture)


def test_list_files(sdk):
    storage, calls, state = sdk
    state["reply"] = Reply(200, {"files": [{"name": "a"}]})

    assert storage.list_files("avatars") == [{"name": "a"}]
    assert storage.list_files() == [{"name": "a"}]
    assert calls[0]["json"] == {"auth_token": "secret-token", "directory": "avatars"}
    assert calls[1]["json"]["directory"] == "all"


@pytest.mark.parametrize("status,error", [(400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError), (404, ServerError)])
def test_list_files_error_mapping(sdk, status, error):
    storage, _, state = sdk
    state["reply"] = Reply(status)
    with pytest.raises(error):
        storage.list_files()


def test_delete_file_success_and_the_boolean_result(sdk):
    storage, calls, state = sdk
    assert storage.delete_file("/storage/abc") is True
    assert calls[0]["json"] == {"auth_token": "secret-token", "file_url": "/storage/abc"}


def test_delete_file_error_mapping(sdk):
    storage, _, state = sdk
    cases = [
        (Reply(400, text="File not found"), FileNotFound),
        (Reply(400, text="bad token"), BadAuthToken),
        (Reply(403, text="Forbidden: owners only"), NotAnAdminOrServerOwner),
        (Reply(403, text="file is in use"), Exception),
        (Reply(404), FileNotFound),
        (Reply(500), ServerError),
    ]
    for reply, error in cases:
        state["reply"] = reply
        with pytest.raises(error):
            storage.delete_file("/storage/abc")


def test_get_file_info(sdk):
    storage, _, state = sdk
    state["reply"] = Reply(200, {"file_info": {"size": 3}})
    assert storage.get_file_info("/storage/abc") == {"size": 3}

    for status, error in ((400, BadAuthToken), (404, FileNotFound), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            storage.get_file_info("/storage/abc")


def test_cleanup_sends_the_subdirectory_and_maps_errors(sdk):
    storage, calls, state = sdk
    storage.cleanup_orphaned_files("avatars")
    storage.cleanup_orphaned_files()
    assert calls[0]["json"] == {"auth_token": "secret-token", "subdirectory": "avatars"}
    assert calls[1]["json"]["subdirectory"] == ""

    for status, error in ((400, BadAuthToken), (403, NotAnAdminOrServerOwner), (500, ServerError)):
        state["reply"] = Reply(status)
        with pytest.raises(error):
            storage.cleanup_orphaned_files()
