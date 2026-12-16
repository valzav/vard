"""A host value that is a set of records, and a response field of a record or of a
set of records, hold the records whole, so they lower for an entity that no state
holds (docs/language-reference.md §4.12, §4.13, §13). A value that refers to a record
of such an entity still does not lower."""

from __future__ import annotations

import unittest

from test_model_scenarios import failed_lines
from test_project import ProjectCase

MODEL = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: listing, bounded, of_owner, picks, sums

codes:
    denied blocked
    bad blocked

entity Request:
    id: int identity
    published: bool
    n: int

describe Derivation:
    host open_requests: set[Request]
    host requests_of(owner: text): set[Request]

event listing(least: int) by staff:
    returns:
        listed: set[Request] = {r in open_requests where r.published and r.n >= least}
        total: int = count({r in open_requests where r.published})

event bounded() by staff:
    requires:
        count({r in open_requests where r.published}) >= 1  else bad
        all r in open_requests:
            r.n >= 0
        else bad

event of_owner(owner: text) by staff:
    returns:
        mine: set[Request] = {r in requests_of(owner) where r.published}

event picks() by staff:
    returns:
        picked: Request
    ensures:
        picked.published

event sums() by staff:
    returns:
        total: int = sum(r.n for r in open_requests)
"""
SCENARIOS = """\
describe ProbeScenarios as Probe from "probe.vard"

let one = Request(id: 1, published: true, n: 5)
let two = Request(id: 2, published: true, n: 1)
let three = Request(id: 3, published: false, n: 9)

scenario "A listing filters and counts the records that the host gives":
    given open_requests == {one, two, three}
    when listing(least: 3) by staff
    then listed == {one}
    then total == 2
    refused denied if missing actor

scenario "A requirement reads each record":
    given open_requests == {one, two, three}
    when bounded() by staff
    then admitted
    refused bad if open_requests == {three}
    refused bad if open_requests == {one, two with (n: -1)}

scenario "A host function gives the records of one owner":
    given requests_of("ada") == {one, three}
    when of_owner(owner: "ada") by staff
    then mine == {one}

scenario "The host chooses a record of the response":
    when picks() by staff
    then picked == one

scenario "A sum reads each record":
    given open_requests == {one, two, three}
    when sums() by staff
    then total == 15
"""
REFERENCES = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: of_one, notifies, of_two

codes:
    denied blocked
    bad blocked

entity Request:
    id: int identity
    published: bool

entity Twice:
    id: int identity

state first: set[Twice]
state second: set[Twice]

describe Derivation:
    host current: Request
    host open_requests: set[Request]
    host seeds: set[Twice]
    action notify(r: Request)

event of_one() by staff:
    requires:
        current.published  else bad

event notifies() by staff:
    effects:
        all r in open_requests where r.published:
            notify(r)

event of_two() by staff:
    returns:
        total: int = count(seeds)
"""
FIELD = """\
describe Probe

contract probe
    actors: staff
    default deny: denied
    events: reads

codes:
    denied blocked

entity Request:
    id: int identity

entity Note:
    id: int identity
    about: Request

state notes: set[Note]

event reads() by staff:
    returns:
        total: int = count(before.notes)
"""
OTHER = """\
describe Other

entity Request:
    id: int identity
    published: bool

describe Derivation:
    host open_requests: set[Request]
"""
NAMED_AS_A_STATE = """\
describe Probe

from "other.vard" import open_requests

contract probe
    actors: staff
    default deny: denied
    events: listing

codes:
    denied blocked

entity Note:
    id: int identity

state Request: set[Note]

event listing() by staff:
    returns:
        total: int = count({r in open_requests where r.published})
"""
# Two files, each with an entity Request that no state holds, and a model whose
# events read the records of one of them each, and of both.
SIDE = """\
describe {name}

entity Request:
    id: int identity
    {field}: int

describe Source:
    host {host}: set[Request]
"""
SIDES = {
    "left.vard": SIDE.format(name="Left", field="n", host="left_requests"),
    "right.vard": SIDE.format(name="Right", field="m", host="right_requests"),
}
TWO_OF_A_NAME = """\
describe Probe

from "left.vard" import left_requests
from "right.vard" import right_requests

contract probe
    actors: staff
    default deny: denied
    events: {events}

codes:
    denied blocked

event one() by staff:
    returns:
        total: int = count({{r in left_requests where r.n > 0}})

event two() by staff:
    returns:
        total: int = count({{r in right_requests where r.m > 0}})

event both() by staff:
    returns:
        total: int = count(left_requests) + count(right_requests)
"""
TWO_SCENARIOS = """\
describe Cases as Probe from "probe.vard"

from "left.vard" import left_requests
from "right.vard" import right_requests
"""
ONE = """
scenario "One":
    given left_requests == {}
    when one() by staff
    then total == 0
"""
TWO = """
scenario "Two":
    given right_requests == {}
    when two() by staff
    then total == 0
"""


class StatelessRecords(ProjectCase):
    def stops(self, files: dict[str, str]) -> list[str]:
        """The events of probe.vard that do not lower, each with what stops it."""
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (0, ""), out)
        if "Events that Vard cannot run yet" not in out:
            return []
        listed = out.split("Events that Vard cannot run yet", 1)[1].splitlines()[1:]
        return [line.split(": ", 1)[1] for line in listed if line.strip()]

    def scenarios(self, text: str) -> tuple[int, str]:
        files = {"probe.vard": MODEL, "probe_scenarios.vard": text}
        code, out, err = self.run_in(files, ".", "scenarios", "probe_scenarios.vard")
        self.assertEqual(err, "")
        return code, out

    def test_whole_records_lower_without_a_state(self):
        self.assertEqual(self.stops({"probe.vard": MODEL}), [])

    def test_the_events_decide_and_answer_as_they_state(self):
        code, out = self.scenarios(SCENARIOS)
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 5 scenarios pass; 9 of 9 lines pass", out)

    def test_a_wrong_answer_is_a_mismatch(self):
        # A record that breaks the event's `ensures` line fails the attempt's line.
        chosen = "when picks() by staff"
        for right, wrong, failed in (
            ("then listed == {one}", "then listed == {one, two}", None),
            ("then listed == {one}", "then listed == {one with (n: 6)}", None),
            ("then total == 2", "then total == 3", None),
            ("then mine == {one}", "then mine == {one, three}", None),
            ("then picked == one", "then picked == three", chosen),
            ("then total == 15", "then total == 14", None),
        ):
            assert SCENARIOS.count(right) == 1, right
            code, out = self.scenarios(SCENARIOS.replace(right, wrong))
            self.assertEqual(code, 1, wrong)
            self.assertEqual(failed_lines(out), [failed or wrong], out)

    def test_a_value_that_refers_to_such_a_record(self):
        # `vard check` refuses a host value of one such record and a field that refers to one (§4.13); a set of them and an argument of an action stop the event.
        problems = self.problems({"probe.vard": REFERENCES})
        self.assertEqual(
            problems,
            [
                "probe.vard:23: host value current refers to a record of Request, and no state holds Request records: a reference points into one state"
            ],
        )
        stop = "no single state holds Request records"
        without = REFERENCES.replace("events: of_one, ", "events: ")
        without = without.replace("    host current: Request\n", "")
        without = (
            without.split("event of_one()")[0]
            + "event notifies()"
            + without.split("event notifies()")[1]
        )
        self.assertEqual(
            self.stops({"probe.vard": without}),
            [
                f"notifies, transition: {stop}",
                "of_two, transition: no single state holds Twice records",
            ],
        )
        self.assertEqual(
            self.problems({"probe.vard": FIELD}),
            [
                "probe.vard:16: field Note.about refers to a record of Request, and no state holds Request records: a reference points into one state"
            ],
        )

    def problems(self, files: dict[str, str]) -> list[str]:
        """The problems that `vard check` reports for probe.vard."""
        code, out, err = self.run_in(files, ".", "check", "probe.vard")
        self.assertEqual((code, err), (1, ""), out)
        return [
            line.strip()
            for line in out.splitlines()
            if line.startswith("   probe.vard:")
        ]

    def test_a_state_of_the_entitys_name_stops_the_event(self):
        files = {"probe.vard": NAMED_AS_A_STATE, "other.vard": OTHER}
        stop = (
            "listing, transition: no state holds Request records, and a state "
            "has the name Request; a program cannot tell them apart"
        )
        self.assertEqual(self.stops(files), [stop])

    def test_each_event_keeps_its_own_names(self):
        # Each event reads the records of one entity Request, so each lowers, in
        # either order of the events.
        for events in ("one, two", "two, one"):
            model = TWO_OF_A_NAME.format(events=events).split("\nevent both")[0]
            self.assertEqual(self.stops({"probe.vard": model, **SIDES}), [], events)

    def test_two_events_run_in_one_file_of_scenarios(self):
        model = TWO_OF_A_NAME.format(events="one, two").split("\nevent both")[0]
        for order in (ONE + TWO, TWO + ONE):
            files = {"probe.vard": model, "cases.vard": TWO_SCENARIOS + order, **SIDES}
            code, out, err = self.run_in(files, ".", "scenarios", "cases.vard")
            self.assertEqual((code, err), (0, ""), out)
            self.assertIn("2 of 2 scenarios pass; 2 of 2 lines pass", out)

    def test_an_event_that_reads_two_entities_of_a_name_stops(self):
        files = {"probe.vard": TWO_OF_A_NAME.format(events="one, two, both"), **SIDES}
        stop = (
            "both, transition: no state holds Request records, and another entity "
            "has the name Request; a program cannot tell them apart"
        )
        self.assertEqual(self.stops(files), [stop])


if __name__ == "__main__":
    unittest.main()
