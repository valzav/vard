"""The implementation of tests/fixtures/sites, and the commands that `vard drive` runs.

    python3 drive/sites.py load       reads the snapshot of a loaded state on stdin
    python3 drive/sites.py send       reads an application snapshot on stdin, prints the answer
    python3 drive/sites.py perform    reads the plan's elements and one case on stdin, prints
                                      the answer
    python3 drive/sites.py read       prints the state that the store holds, as
                                      `vard snapshot` does

The store is one JSON file beside this script, with the sites of the workspace and the
notes of one site. The project implements no interface. Its perform command stands for
one: it opens the page that starts the case's path, with the site `alpha` for a parameter
whose value the runner chooses, fills the form from the values that the path gives the
draft, as a person types them, and sends what the element then sends. A required field
that is empty stops the submit, as a browser stops it, and the command then answers that
the interface stopped the attempt.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

STORE = Path(__file__).with_name("sites.json")
STATES = ("sites", "notes")
# The site whose page the perform command opens, where the runner chooses the site.
SITE = "alpha"


class Refused(Exception):
    """The event refuses the attempt, in the implementation's own words. `[drive.codes]`
    of vard.toml gives the word of each code of specs/sites.vard."""


def stored() -> dict:
    found = json.loads(STORE.read_text()) if STORE.exists() else {}
    return {name: found.get(name, {}) for name in STATES}


def add_site(store: dict, site: str, title: str | None = None) -> dict:
    sites = store["sites"]
    if site in sites:
        raise Refused("EXISTS")
    if site == "":
        raise Refused("UNNAMED")
    sites[site] = {} if title is None else {"title": title}
    return {}


def add_note(store: dict, note: str, body: str) -> dict:
    if note in store["notes"]:
        raise Refused("EXISTS")
    store["notes"][note] = {"body": body}
    return {}


def remove_note(store: dict, note: str) -> dict:
    if note not in store["notes"]:
        raise Refused("MISSING")
    del store["notes"][note]
    return {}


EVENTS = {event.__name__: event for event in (add_site, add_note, remove_note)}


def load(snapshot: dict) -> None:
    """Hold exactly the snapshot's states; a state that it does not give is empty."""
    state = snapshot["state"]
    STORE.write_text(json.dumps({name: state.get(name, {}) for name in STATES}))


def send(snapshot: dict) -> dict:
    """Perform the attempt. Only an editor may send an event."""
    attempt = snapshot["attempt"]
    store = stored()
    try:
        if attempt.get("actor") != "editor":
            raise Refused("FORBIDDEN")
        response = EVENTS[attempt["event"]](store, **attempt["args"])
    except Refused as refusal:
        return {"refused": str(refusal)}
    STORE.write_text(json.dumps(store))
    return {"response": response}


def read() -> dict:
    """The states that the store holds, in the form that `vard snapshot` prints."""
    return {"state": stored()}


def perform(given: dict) -> dict:
    """Perform a case of the interface: fill the inputs of the element that sends, from
    the values that the case's path gives, and send what the element then sends."""
    case = given["case"]
    if "shown" in case:
        load({"state": case["state"], "host": case["host"]})
    elements = {element["id"]: element for element in given["elements"]}
    sender = elements[case["path"][-1]["element"]]
    sent = sender["slots"][case["sends"]["slot"]]
    # The page that starts the path, opened with the runner's own value for each
    # parameter that no argument decides. Only the page of the site `alpha` has notes.
    start = case["path"][0]
    opened = {
        name: SITE if value.get("runner") else value
        for name, value in start.get("parameters", {}).items()
    }
    if opened and opened != {"site": SITE}:
        return {"problems": [f"no page of the site {opened}"]}
    names: dict = {}
    for step in case["path"]:
        names.update(step.get("with", {}))
    required = {
        field["field"]
        for input in sender["slots"].get("input", [])
        for field in input["fields"]
        if not field.get("optional")
    }
    args = {}
    for parameter, written in sent["arguments"].items():
        if not isinstance(written, dict):
            args[parameter] = written
            continue
        first, *rest = written["name"].split(".")
        held = names[first]
        if "fields" in held:
            # A field that the path gives no value, or null, stays empty.
            value = held["fields"].get(rest[0])
            if value == "" and rest[0] in required:
                return {"stopped": True}
            if value is not None:
                args[parameter] = value
        elif "key" in held:
            args[parameter] = held["key"]
        else:
            args[parameter] = held["value"]
    attempt = {"event": sent["event"], "args": args}
    if "actor" in case["sends"]:
        attempt["actor"] = case["sends"]["actor"]
    return send({"attempt": attempt})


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
        sys.exit("usage: sites.py load | send | perform | read")
