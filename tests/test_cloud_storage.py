"""Cloud disks are ephemeral. Durable state must live in Postgres, not a file."""

from __future__ import annotations

from pathlib import Path

from src.storage.db import ephemeral_storage_warning, open_sqlite
from src.storage.sql import adapt_sql, uses_postgres


def test_sqlite_is_the_local_default(monkeypatch):
    monkeypatch.delenv("JINX_DATABASE_URL", raising=False)
    assert uses_postgres() is False


def test_postgres_url_selects_the_shared_backend(monkeypatch):
    monkeypatch.setenv("JINX_DATABASE_URL", "postgresql://jinx:pw@localhost/jinx")
    assert uses_postgres() is True


def test_placeholders_are_rewritten_for_postgres():
    sql, params = adapt_sql(
        "SELECT * FROM memories WHERE user_id = ? AND id = ?",
        ("default", 3),
        dialect="postgres",
    )
    assert "?" not in sql
    assert "%s" in sql
    assert params == ("default", 3)


def test_sqlite_placeholders_are_left_alone():
    sql, params = adapt_sql(
        "SELECT * FROM memories WHERE user_id = ?",
        ("default",),
        dialect="sqlite",
    )
    assert "?" in sql
    assert params == ("default",)


def test_autoincrement_and_blob_are_rewritten_for_postgres():
    sql, _ = adapt_sql(
        "CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, embedding BLOB)",
        (),
        dialect="postgres",
    )
    assert "AUTOINCREMENT" not in sql.upper()
    assert "BLOB" not in sql.upper()
    assert "BYTEA" in sql.upper()
    assert "GENERATED" in sql.upper() or "IDENTITY" in sql.upper()


def test_pragma_table_info_becomes_information_schema():
    sql, params = adapt_sql("PRAGMA table_info(memories)", (), dialect="postgres")
    assert "information_schema.columns" in sql.lower()
    assert "memories" in sql.lower() or params == ("memories",)


def test_other_pragmas_are_noops_on_postgres():
    sql, _ = adapt_sql("PRAGMA journal_mode=WAL", (), dialect="postgres")
    assert sql is None or sql == ""


def test_container_without_a_database_url_warns(monkeypatch, tmp_path):
    monkeypatch.delenv("JINX_DATABASE_URL", raising=False)
    monkeypatch.delenv("JINX_DATA_DIR", raising=False)
    monkeypatch.setattr(
        "src.storage.db.running_in_container",
        lambda: True,
    )
    warning = ephemeral_storage_warning()
    assert warning is not None
    assert "JINX_DATABASE_URL" in warning


def test_local_runs_do_not_warn(monkeypatch):
    monkeypatch.delenv("JINX_DATABASE_URL", raising=False)
    monkeypatch.delenv("JINX_DATA_DIR", raising=False)
    monkeypatch.setattr("src.storage.db.running_in_container", lambda: False)
    assert ephemeral_storage_warning() is None


def test_postgres_url_silences_the_warning(monkeypatch):
    monkeypatch.setenv("JINX_DATABASE_URL", "postgresql://jinx:pw@localhost/jinx")
    monkeypatch.setattr("src.storage.db.running_in_container", lambda: True)
    assert ephemeral_storage_warning() is None


def test_mounted_data_dir_silences_the_warning(monkeypatch, tmp_path):
    monkeypatch.delenv("JINX_DATABASE_URL", raising=False)
    monkeypatch.setenv("JINX_DATA_DIR", str(tmp_path / "durable"))
    monkeypatch.setattr("src.storage.db.running_in_container", lambda: True)
    assert ephemeral_storage_warning() is None


def test_open_sqlite_still_works_for_local_files(tmp_path):
    path = tmp_path / "check.db"
    connection = open_sqlite(path)
    try:
        connection.execute("CREATE TABLE ping (id INTEGER)")
        connection.commit()
    finally:
        connection.close()
    assert path.exists()
    assert Path(path).stat().st_size >= 0
