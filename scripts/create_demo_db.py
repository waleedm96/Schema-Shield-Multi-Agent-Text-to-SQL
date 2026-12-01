"""Create a small SQLite database for the local demo."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    path = parser.parse_args().output
    fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/sqlite.sql"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb"):
            pass
    except FileExistsError:
        parser.error(f"{path} already exists. Choose a different output path.")
    try:
        with closing(sqlite3.connect(path)) as db:
            db.executescript(fixture.read_text(encoding="utf-8"))
    except (OSError, sqlite3.Error):
        path.unlink(missing_ok=True)
        raise
    print(f"Created {path}")


if __name__ == "__main__":
    main()
