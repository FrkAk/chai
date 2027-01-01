"""Only the owner's finished portrait is stored and it travels in the backup."""

import base64
import io
import json
import random
import sqlite3
import zlib
from contextlib import closing

import pytest
from PIL import Image, PngImagePlugin

from chai.career import CareerService
from chai.career.photo import checked_png
from chai.errors import DomainError
from chai.store.migrations import upgrade
from chai.store.operations import restore_database
from chai.store.snapshots import export_records
from chai.workspace import Workspace


def portrait(size=512, note=None, color="teal"):
    """Make an invented PNG with optional location metadata."""
    picture = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    if note:
        metadata.add_text("Location", note)
    Image.new("RGBA", (size, size), color).save(picture, format="PNG", pnginfo=metadata)
    return picture.getvalue()


def test_only_complete_bounded_pngs_without_metadata_are_kept():
    """Reject extra chunks, bad checksums, forged dimensions and extra compressed data."""
    original = portrait()
    assert checked_png(base64.b64encode(original).decode()) == original

    def changed(data):
        """Replace the compressed scanlines and keep their checksum correct."""
        body = b"IDAT" + data
        return (
            original[:33]
            + len(data).to_bytes(4)
            + body
            + zlib.crc32(body).to_bytes(4)
            + original[-12:]
        )

    for bad in (
        b"not a PNG",
        portrait(256),
        portrait(note="Secret station"),
        original + b"more",
        original[:48] + original[49:],
        original[:-1],
        changed(zlib.compress(bytes(512 * 2049 + 1))),
        changed(zlib.compress(bytes(512 * 2049)) + b"hidden"),
        changed(zlib.compress(b"\x05" * (512 * 2049))),
        changed(b"broken"),
        changed(zlib.compress(bytes(42))),
    ):
        with pytest.raises(DomainError, match="crop"):
            checked_png(base64.b64encode(bad).decode())


def test_photo_is_versioned_private_and_in_the_backup(app, client, agent_token, tmp_path):
    """A change in a second window wins over a stale save or delete."""
    ws = app.state.workspace
    path = "/api/v1/career/photo"
    png = base64.b64encode(portrait()).decode()
    assert client.get(path).json() == {"version": 0, "png": None}
    assert client.put(path, json={"expected_version": 0, "png": "invalid"}).status_code == 422
    body = {"expected_version": 0, "png": png}
    saved = client.put(path, json=body).raise_for_status().json()
    assert client.get(path).json() == saved == {"version": 1, "png": png}
    assert client.put(path, json=body).status_code == 409
    assert (
        client.delete(path + "?expected_version=1", headers=agent_token["headers"]).status_code
        == 403
    )
    assert png not in client.get("/api/v1/career/profile").text
    assert png not in "".join(export_records(ws.db))
    backup = tmp_path / "with-photo.sqlite"
    ws.db.backup(backup)
    client.put(path, json=body | {"expected_version": 1}).raise_for_status()
    assert client.delete(path + "?expected_version=1").status_code == 409
    assert client.delete(path + "?expected_version=2").json() == {"version": 3, "png": None}
    assert not ws.db.all("SELECT version FROM cv_photos")
    restore_database(ws, backup)
    assert ws.career.get_photo() == saved


def test_a_workspace_before_photos_opens_and_restores_without_one(tmp_path):
    """A layout-four backup keeps the person's profile through startup and restore."""
    path = tmp_path / "chai.sqlite"
    backup = tmp_path / "old.sqlite"
    old = upgrade.SCHEMA_SQL.read_text().split("CREATE TABLE cv_photos")[0]
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(old + "PRAGMA user_version=4;")
        conn.execute(
            "INSERT INTO settings VALUES('profile',?,1,'2026-01-01')",
            (json.dumps({"name": "Ayla"}),),
        )
        conn.commit()
    backup.write_bytes(path.read_bytes())
    ws = Workspace(path)
    career = CareerService(ws)
    assert career.get_profile()["name"] == "Ayla" and career.get_photo()["png"] is None
    career.change_photo(0, base64.b64encode(portrait()).decode())
    career.change_photo(1, None)
    assert portrait() not in upgrade.files(path).pre_upgrade.read_bytes()
    assert portrait() not in path.read_bytes()
    career.change_photo(2, base64.b64encode(portrait()).decode())
    restore_database(ws, backup)
    assert career.get_profile()["name"] == "Ayla" and career.get_photo()["png"] is None
    assert ws.db.one("PRAGMA user_version")["user_version"] == upgrade.SCHEMA_VERSION


@pytest.mark.parametrize("checkpoint", [True, False])
def test_removed_photo_leaves_no_bytes_in_workspace_wal_or_new_backup(app, tmp_path, checkpoint):
    """Keep a connection open so closing the writer cannot clear the log for us."""
    ws = app.state.workspace
    png = portrait()
    path = ws.db.path
    wal = path.with_name(path.name + "-wal")
    with ws.db.connect() as reader:
        ws.career.change_photo(0, base64.b64encode(png).decode())
        assert png in wal.read_bytes()
        if checkpoint:
            reader.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            assert png in path.read_bytes()
        ws.career.change_photo(1, None)
        backup = tmp_path / "after.sqlite"
        ws.db.backup(backup)
        for file in (path, wal, backup):
            assert png not in file.read_bytes(), file.name


def test_replacing_a_photo_clears_its_overflow_pages(app):
    """Check distinctive fragments across a large PNG split over many SQLite pages."""
    ws = app.state.workspace
    stream = io.BytesIO()
    pixels = random.Random(7).randbytes(512 * 512 * 3)
    Image.frombytes("RGB", (512, 512), pixels).save(stream, format="PNG")
    png = stream.getvalue()
    ws.career.change_photo(0, base64.b64encode(png).decode())
    samples = [png[i : i + 64] for i in range(512, len(png) - 64, 8192)]
    before = ws.db.path.read_bytes()
    assert any(sample in before for sample in samples)
    ws.career.change_photo(1, base64.b64encode(portrait()).decode())
    after = ws.db.path.read_bytes()
    assert not any(sample in after for sample in samples)
    assert portrait() in after


def test_a_discarded_paper_leaves_no_bytes_when_the_photo_went_first(app, tmp_path):
    """The PDF of a CV can hold the picture, so it is erased without a photo in Profile."""
    db = app.state.workspace.db
    paper = b"An invented paper with a picture. " * 400
    db.execute("INSERT INTO blobs(sha256,content,size) VALUES('paper',?,?)", (paper, len(paper)))
    wal = db.path.with_name(db.path.name + "-wal")
    with db.connect() as reader:
        reader.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert paper[:1000] in db.path.read_bytes()
        db.collect_blobs()
        backup = tmp_path / "after.sqlite"
        db.backup(backup)
        for file in (db.path, wal, backup):
            assert paper[:1000] not in file.read_bytes(), file.name


@pytest.mark.parametrize("replace", [False, True])
def test_busy_photo_checkpoint(app, client, replace):
    """Report the saved change, then erase old pages even after restarting."""
    ws = app.state.workspace
    db = ws.db
    old = portrait()
    ws.career.change_photo(0, base64.b64encode(old).decode())
    path = "/api/v1/career/photo"
    with db.connect() as idle, db.connect() as reader:
        idle.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM cv_photos").fetchall()
        if replace:
            png = base64.b64encode(portrait(color="navy")).decode()
            reply = client.put(path, json={"expected_version": 1, "png": png})
        else:
            png = None
            reply = client.delete(path + "?expected_version=1")
        assert reply.json() == {"version": 2, "png": png, "cleanup_pending": True}
        assert client.get(path).json() == {"version": 2, "png": png}
        assert old in db.path.read_bytes()
        reopened = Workspace(db.path).db if replace else db
        reopened.retry_cleanup()
        reader.rollback()
        reopened.retry_cleanup()
        assert old not in db.path.read_bytes()
        assert not db.path.with_name(db.path.name + "-wal").stat().st_size
