"""A small implementation of the events of specs/actions.vard over SQLite, with the
commands that `vard drive` runs (docs/cli.md). The tests of `vard drive` run the project's
scenarios, its journeys, and the cases of its interface, against it, and against copies of
it with one fault each.

    python3 drive/crm.py load       reads the snapshot of a loaded state on stdin
    python3 drive/crm.py send       reads an application snapshot on stdin, prints the answer
    python3 drive/crm.py perform    reads the plan's elements and one case on stdin, prints
                                    the answer
    python3 drive/crm.py read       prints the state that the database holds, as
                                    `vard snapshot` does; vard.toml reads the state by its
                                    map instead, and the tests of `read` name this command

The project implements no interface. Its perform command stands for one: it sends the
attempt that the case's element must send, as an interface without a fault does. For a
case with `shown`, it first stores the state that the attempt must meet.

The file is one script that imports nothing of its own, so that running it writes nothing
beside it but the database.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from pathlib import Path

DATABASE = Path(__file__).with_name("crm.db")
FIELDS = ("name", "company", "email", "phone", "stage")
COLUMNS = ", ".join(("id", *FIELDS))
TABLES = ("customers", "seed")


class Refused(Exception):
    """The event refuses the attempt, in the implementation's own words. `[drive.codes]`
    of vard.toml gives the word of each code of specs/actions.vard."""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE)
    for table in TABLES:
        conn.execute(
            f"create table if not exists {table} (id text primary key, "
            f"{', '.join(f'{name} text not null' for name in FIELDS)})"
        )
    return conn


def insert(conn: sqlite3.Connection, table: str, ident: str, fields: dict) -> None:
    conn.execute(
        f"insert into {table} ({COLUMNS}) values (?, ?, ?, ?, ?, ?)",
        (ident, *(fields[name] for name in FIELDS)),
    )


def existing(conn: sqlite3.Connection, ident: str) -> None:
    if (
        conn.execute("select 1 from customers where id = ?", (ident,)).fetchone()
        is None
    ):
        raise Refused("NOT_FOUND")


def create_customer(conn: sqlite3.Connection, input: dict) -> dict:
    new_id = uuid.uuid4().hex
    insert(conn, "customers", new_id, input)
    return {"new_id": new_id}


def update_customer(conn: sqlite3.Connection, id: str, input: dict) -> dict:
    existing(conn, id)
    conn.execute("delete from customers where id = ?", (id,))
    insert(conn, "customers", id, input)
    return {}


def delete_customer(conn: sqlite3.Connection, id: str) -> dict:
    existing(conn, id)
    conn.execute("delete from customers where id = ?", (id,))
    return {}


def move_customer(conn: sqlite3.Connection, id: str, stage: str) -> dict:
    existing(conn, id)
    conn.execute("update customers set stage = ? where id = ?", (stage, id))
    return {}


def reset_customers(conn: sqlite3.Connection) -> dict:
    conn.execute("delete from customers")
    conn.execute(f"insert into customers ({COLUMNS}) select {COLUMNS} from seed")
    return {}


EVENTS = {
    event.__name__: event
    for event in (
        create_customer,
        update_customer,
        delete_customer,
        move_customer,
        reset_customers,
    )
}


def hold_seed(conn: sqlite3.Connection, host: dict) -> None:
    """Hold `seed_customers` of these host values as the seed, when they state one."""
    if "seed_customers" in host:
        conn.execute("delete from seed")
        for ident, fields in host["seed_customers"].items():
            insert(conn, "seed", ident, fields)


def load(snapshot: dict) -> None:
    """Hold exactly the snapshot's customers, and its `seed_customers` as the seed."""
    DATABASE.unlink(missing_ok=True)
    with connect() as conn:
        for ident, fields in snapshot["state"]["customers"].items():
            insert(conn, "customers", ident, fields)
        hold_seed(conn, snapshot["host"])


def send(snapshot: dict) -> dict:
    """Perform the attempt. Only a user may send an event.

    A journey may change the seed between two of its steps, and nothing is loaded
    between them. So the seed of the snapshot is held again before each attempt."""
    attempt = snapshot["attempt"]
    try:
        with connect() as conn:
            hold_seed(conn, snapshot.get("host", {}))
            if attempt.get("actor") != "user":
                raise Refused("FORBIDDEN")
            return {"response": EVENTS[attempt["event"]](conn, **attempt["args"])}
    except Refused as refusal:
        return {"refused": str(refusal)}


def read() -> dict:
    """The customers that the database holds, in the form that `vard snapshot` prints."""
    with connect() as conn:
        rows = conn.execute(f"select {COLUMNS} from customers").fetchall()
    customers = {ident: dict(zip(FIELDS, values)) for ident, *values in rows}
    return {"state": {"customers": customers}}


def perform(given: dict) -> dict:
    """Perform a case of the interface: send what its element sends. A case with
    `shown` is a view of a state that the implementation no longer holds: the state that
    it holds is stored before the attempt is sent.

    The case of a step of a journey meets the state that the steps before left, and
    nothing is loaded for it. Its host values are held before the attempt, as `send`
    holds them."""
    case = given["case"]
    if "shown" in case:
        load({"state": case["state"], "host": case["host"]})
    sends = case["sends"]
    attempt = {"event": sends["event"], "args": sends["arguments"]}
    if "actor" in sends:
        attempt["actor"] = sends["actor"]
    return send({"host": case["host"], "attempt": attempt})


if __name__ == "__main__":
    given = json.load(sys.stdin)
    if sys.argv[1:] == ["load"]:
        load(given)
    elif sys.argv[1:] == ["send"]:
        json.dump(send(given), sys.stdout)
    elif sys.argv[1:] == ["perform"]:
        json.dump(perform(given), sys.stdout)
    elif sys.argv[1:] == ["read"]:
        json.dump(read(), sys.stdout)
    else:
        sys.exit("usage: crm.py load | send | perform | read")
