"""Postconditions that are conditions, defining lines and the frame, records compared
field by field, `all` in `ensures`, two sets compared, and a list of structures in a
response."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fixtures import model_file

from vard import app_snapshot, application, asked
from vard.parse import CompileError
from vard.prepared import Prepared
from vard.schema import Schema
from vard.snapshot import SnapshotError

MODEL = """\
contract probe
    actors: staff
    default deny: denied

codes:
    denied  blocked
    bad     blocked

entity Item:
    id: int identity
    tag: text

entity Log:
    id: int identity
    note: text

state items: set[Item]

state logs: set[Log]

entity Mark:
    id: int identity

state marks: set[Mark]

entity Noted:
    id: int identity
    note: text?

state noted: set[Noted]

struct Picked:
    item_id: int
    tag: text
    note: text?

struct Bounded:
    item_id: int where value > 0 else bad
    tag: text

"""
ONE = {"1": {"tag": "a"}, "2": {"tag": "b"}}
LOGS = {"7": {"note": "x"}}


def verdict(
    body: str,
    args: dict,
    after: dict,
    response: dict | None = None,
    actor: str | None = "staff",
    before: dict | None = None,
    logs_after: dict | None = None,
    marks: tuple[dict, dict] = ({}, {}),
    noted: tuple[dict, dict] = ({}, {}),
    kept: tuple[dict, dict] | None = None,
    extra: str = "",
    host: dict | None = None,
) -> list:
    """The verdicts of the transition: `conforms`, or each (`mismatch`, line)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "probe.vard"
        # `kept`, a second state of items, joins the model only where a test gives it,
        # since a response of items needs a single state of them.
        if kept is not None:
            extra = "state kept: set[Item]\n\n" + extra
        source = model_file(MODEL + extra + body)
        path.write_text(source)
        schema = Schema(application.load(str(path)))
        program = asked.event(Prepared(schema), "test", transition=True)
        event, file = schema.event("test")
        attempt = {"event": "test", "args": args}
        if actor is not None:
            attempt["actor"] = actor
        snap: dict = {
            "state": {
                "items": ONE if before is None else before,
                "logs": LOGS,
                "marks": marks[0],
                "noted": noted[0],
            },
            "after": {
                "items": after,
                "logs": LOGS if logs_after is None else logs_after,
                "marks": marks[1],
                "noted": noted[1],
            },
            "attempt": attempt,
        }
        if kept is not None:
            snap["state"]["kept"], snap["after"]["kept"] = kept
        if host is not None:
            snap["host"] = host
        if response is not None:
            snap["response"] = response
        rows = app_snapshot.to_relations(
            schema, event, file, snap, program.hosts, transition=True
        )
        found = program.answer(rows, None)
        lines = source.splitlines()
        result = []
        for form, site in sorted(found["transition"]):
            if ":" in site:
                result.append((form, lines[int(site.rsplit(":", 1)[1]) - 1].strip()))
            else:
                result.append((form, site))
        return result


# A line that reads the state after the event needs a defining line of that state
# in its event (§6). The probes that read items after the event state it with
# `missing after.items[0]`, which frees no record: no snapshot here holds the item 0.
CONFORMS = [("conforms", "none")]
FRAME = ("mismatch", "state items: set[Item]")
CHANGED = {"1": {"tag": "z"}, "2": {"tag": "b"}}


class Conditions(unittest.TestCase):
    BODY = """\
event test(id: int) by staff:
    requires:
        id > 0  else bad
    ensures:
        missing after.items[0]
        exists after.items[id]
"""

    def test_a_condition_on_the_state_after(self):
        self.assertEqual(verdict(self.BODY, {"id": 1}, ONE), CONFORMS)
        self.assertEqual(
            verdict(self.BODY, {"id": 9}, ONE),
            [("mismatch", "exists after.items[id]")],
        )

    def test_a_condition_that_reads_a_record_keeps_its_frame(self):
        self.assertEqual(verdict(self.BODY, {"id": 1}, CHANGED), [FRAME])

    def test_the_other_records_keep_their_frame(self):
        frame = [("mismatch", "state items: set[Item]")]
        for after in (
            {"1": {"tag": "a"}, "2": {"tag": "z"}},
            {"1": {"tag": "a"}},
            {**ONE, "3": {"tag": "c"}},
        ):
            with self.subTest(after):
                self.assertEqual(verdict(self.BODY, {"id": 1}, after), frame)

    def test_a_line_that_reads_the_state_after_lets_nothing_change(self):
        # Adding a check never weakens a specification (§6).
        for line in (
            "true",
            "true or exists after.items[id]",
            "count(after.items) >= 0",
            "some(i in before.items where exists after.items[i.id])",
            "after.items != before.items or true",
            "after.items == (if id > 0 then after.items else after.items)",
        ):
            with self.subTest(line):
                body = self.BODY.replace("exists after.items[id]", line)
                self.assertEqual(verdict(body, {"id": 1}, ONE), CONFORMS)
                self.assertEqual(verdict(body, {"id": 1}, CHANGED), [FRAME])
                self.assertEqual(verdict(body, {"id": 1}, {"1": {"tag": "z"}}), [FRAME])

    def test_missing_removes_the_record(self):
        line = "missing after.items[id]"
        body = self.BODY.replace("exists after.items[id]", line)
        self.assertEqual(verdict(body, {"id": 1}, {"2": {"tag": "b"}}), CONFORMS)
        self.assertEqual(verdict(body, {"id": 1}, ONE), [("mismatch", line)])
        self.assertEqual(verdict(body, {"id": 1}, {}), [FRAME])

    def test_a_whole_state_reads_either_way_round(self):
        line = "{i in before.items where i.id != id} == after.items"
        body = self.BODY.replace("exists after.items[id]", line)
        self.assertEqual(verdict(body, {"id": 1}, {"2": {"tag": "b"}}), CONFORMS)
        self.assertEqual(verdict(body, {"id": 1}, ONE), [("mismatch", line)])

    def test_a_condition_on_the_whole_state_beside_a_record_line(self):
        source = """\
event test(id: int) by staff:
    let:
        i = before.items[id]
    requires:
        exists i  else bad
    ensures:
        after.items[id] == i with (tag: "z")
        count(after.items) > 1
"""
        self.assertEqual(verdict(source, {"id": 1}, CHANGED), CONFORMS)
        self.assertEqual(
            verdict(source, {"id": 1}, {"1": {"tag": "z"}, "2": {"tag": "z"}}),
            [FRAME],
        )
        self.assertEqual(
            verdict(source, {"id": 1}, {"1": {"tag": "z"}}),
            [FRAME, ("mismatch", "count(after.items) > 1")],
        )

    def test_another_state_keeps_its_frame(self):
        self.assertEqual(
            verdict(self.BODY, {"id": 1}, ONE, logs_after={}),
            [("mismatch", "state logs: set[Log]")],
        )

    def test_a_refused_attempt_keeps_the_frame_of_that_state(self):
        self.assertEqual(
            verdict(self.BODY, {"id": 1}, {"1": {"tag": "z"}}, actor=None),
            [("mismatch", "state items: set[Item]")],
        )

    def test_a_condition_that_does_not_read_after_keeps_the_frame(self):
        body = """\
event test(id: int) by staff:
    requires:
        id > 0  else bad
    ensures:
        id != 5
"""
        self.assertEqual(verdict(body, {"id": 1}, ONE), CONFORMS)
        self.assertEqual(verdict(body, {"id": 5}, ONE), [("mismatch", "id != 5")])
        self.assertEqual(
            verdict(body, {"id": 1}, {"1": {"tag": "z"}, "2": {"tag": "b"}}),
            [("mismatch", "state items: set[Item]")],
        )

    def test_a_record_postcondition_beside_a_condition_on_that_record(self):
        source = """\
event test(id: int) by staff:
    let:
        i = before.items[id]
    requires:
        exists i  else bad
    ensures:
        after.items[id] == i with (tag: "z")
        after.items[id].tag != "a"
"""
        changed = {"1": {"tag": "z"}, "2": {"tag": "b"}}
        self.assertEqual(verdict(source, {"id": 1}, changed), CONFORMS)
        self.assertEqual(
            verdict(source, {"id": 1}, ONE),
            [
                ("mismatch", 'after.items[id] == i with (tag: "z")'),
                ("mismatch", 'after.items[id].tag != "a"'),
            ],
        )
        self.assertEqual(
            verdict(source, {"id": 1}, {"1": {"tag": "z"}, "2": {"tag": "z"}}),
            [("mismatch", "state items: set[Item]")],
        )

    def test_a_whole_postcondition_beside_a_condition_on_a_record(self):
        source = """\
event test(id: int) by staff:
    requires:
        id > 0  else bad
    ensures:
        after.items == {i in before.items where i.id != id}
        missing after.items[id]
"""
        self.assertEqual(verdict(source, {"id": 1}, {"2": {"tag": "b"}}), CONFORMS)
        self.assertEqual(
            verdict(source, {"id": 1}, ONE),
            [
                ("mismatch", "after.items == {i in before.items where i.id != id}"),
                ("mismatch", "missing after.items[id]"),
            ],
        )


class AllInEnsures(unittest.TestCase):
    def test_all_holds_for_each_item_with_a_where(self):
        body = """\
event test(ids: list[int]) by staff:
    requires:
        count(ids) >= 0  else bad
    ensures:
        missing after.items[0]
        all i in ids where i != 0:
            exists after.items[i]
"""
        self.assertEqual(verdict(body, {"ids": [1, 2, 0]}, ONE), CONFORMS)
        self.assertEqual(
            verdict(body, {"ids": [1, 9]}, ONE),
            [("mismatch", "exists after.items[i]")],
        )

    def test_a_record_for_each_item_frees_only_those_records(self):
        body = """\
event test(ids: list[int]) by staff:
    requires:
        count(ids) >= 0  else bad
    ensures:
        all i in ids:
            exists before.items[i]
            when exists before.items[i]:
                after.items[i] == before.items[i] with (tag: "z")
"""
        z = {"tag": "z"}
        self.assertEqual(
            verdict(body, {"ids": [1]}, {"1": z, "2": {"tag": "b"}}), CONFORMS
        )
        self.assertEqual(verdict(body, {"ids": [1, 2]}, {"1": z, "2": z}), CONFORMS)
        self.assertEqual(
            verdict(body, {"ids": [1]}, {"1": z, "2": z}),
            [("mismatch", "state items: set[Item]")],
        )

    def test_a_quantifier_hides_a_binding_of_its_name(self):
        body = """\
let present(x: Item?) = exists x

event test(id: int, ids: list[int]) by staff:
    let key = id
    requires:
        true else bad
    ensures:
        missing after.items[0]
        all key in ids:
            present(after.items[key])
"""
        self.assertEqual(verdict(body, {"id": 9, "ids": [1]}, ONE), CONFORMS)
        self.assertEqual(
            verdict(body, {"id": 2, "ids": [9]}, ONE),
            [("mismatch", "present(after.items[key])")],
        )
        self.assertEqual(verdict(body, {"id": 9, "ids": [1]}, CHANGED), [FRAME])

    def test_a_binding_read_under_a_quantifier_reads_the_events_names(self):
        body = """\
event test(id: int, ids: list[int]) by staff:
    let key = id
    let mine = after.items[key]
    requires:
        true else bad
    ensures:
        missing after.items[0]
        all key in ids:
            exists mine
"""
        self.assertEqual(verdict(body, {"id": 2, "ids": [1]}, ONE), CONFORMS)
        self.assertEqual(
            verdict(body, {"id": 9, "ids": [1]}, ONE), [("mismatch", "exists mine")]
        )
        self.assertEqual(verdict(body, {"id": 2, "ids": [1]}, CHANGED), [FRAME])


class Records(unittest.TestCase):
    def test_a_record_of_its_key_alone_still_meets_its_requirement(self):
        body = """\
event test(id: int, new_id: int) by staff:
    let:
        m = before.marks[id]
    requires:
        exists m  else bad
    ensures:
        after.marks[id] == m with (id: new_id)
"""
        one = {"1": {}}
        self.assertEqual(
            verdict(body, {"id": 1, "new_id": 1}, ONE, marks=(one, one)), CONFORMS
        )
        self.assertEqual(
            verdict(body, {"id": 1, "new_id": 2}, ONE, marks=(one, one)),
            [("mismatch", "after.marks[id] == m with (id: new_id)")],
        )

    def test_each_item_requires_its_own_record(self):
        body = """\
event test() by staff:
    returns:
        picked: list[Picked]
    requires:
        true  else bad
    ensures:
        all p in picked:
            exists before.noted[p.item_id]
            when exists before.noted[p.item_id]:
                after.noted[p.item_id] == before.noted[p.item_id] with (note: p.note)
"""
        line = "after.noted[p.item_id] == before.noted[p.item_id] with (note: p.note)"
        with_note = {"item_id": 1, "tag": "a", "note": "n"}
        without = {"item_id": 1, "tag": "a"}
        was = {"1": {"note": "o"}}
        noted = {"1": {"note": "n"}}
        self.assertEqual(
            verdict(body, {}, ONE, {"picked": [with_note]}, noted=(was, noted)),
            CONFORMS,
        )
        self.assertEqual(
            verdict(
                body, {}, ONE, {"picked": [with_note, without]}, noted=(was, noted)
            ),
            [("mismatch", line)],
        )
        self.assertEqual(
            verdict(body, {}, ONE, {"picked": [without]}, noted=(was, {"1": {}})),
            CONFORMS,
        )

    def test_all_over_the_state_after_reads_it(self):
        body = """\
event test() by staff:
    requires:
        true  else bad
    ensures:
        missing after.items[0]
        all i in after.items:
            i.tag == "z"
"""
        z = {"1": {"tag": "z"}, "2": {"tag": "z"}}
        self.assertEqual(verdict(body, {}, z), [FRAME])
        self.assertEqual(verdict(body, {}, ONE), [("mismatch", 'i.tag == "z"')])

    def test_a_when_over_a_record_after_keeps_its_frame(self):
        body = """\
event test(id: int) by staff:
    requires:
        true  else bad
    ensures:
        missing after.items[0]
        when exists after.items[id]:
            id != 2
"""
        self.assertEqual(verdict(body, {"id": 1}, ONE), CONFORMS)
        self.assertEqual(verdict(body, {"id": 2}, ONE), [("mismatch", "id != 2")])
        self.assertEqual(verdict(body, {"id": 1}, CHANGED), [FRAME])


class RecordEquality(unittest.TestCase):
    """Two records compare field by field wherever `==` stands (§5.1)."""

    @staticmethod
    def body(line: str) -> str:
        return f"""\
event test(id: int) by staff:
    requires:
        exists before.items[id]  else bad
    ensures:
        {line}
"""

    def test_a_record_line_compares_fields_either_way_round(self):
        for line in (
            "after.items[id] == before.items[id]",
            "before.items[id] == after.items[id]",
        ):
            with self.subTest(line):
                self.assertEqual(verdict(self.body(line), {"id": 1}, ONE), CONFORMS)
                self.assertEqual(
                    verdict(self.body(line), {"id": 1}, CHANGED), [("mismatch", line)]
                )

    def test_a_comparison_inside_a_condition_compares_fields(self):
        for line in (
            "(after.items[id] == before.items[id]) and true",
            "not (after.items[id] != before.items[id])",
        ):
            with self.subTest(line):
                # The removal frees the record at id from what the requirement
                # establishes, so the line reads it under a guard.
                body = self.body(
                    "missing after.items[0]\n        when exists after.items[id]:\n"
                    f"            {line}"
                )
                self.assertEqual(verdict(body, {"id": 1}, ONE), CONFORMS)
                self.assertEqual(
                    verdict(body, {"id": 1}, CHANGED), [FRAME, ("mismatch", line)]
                )

    def test_records_of_two_states_compare_fields(self):
        line = "before.items[id] == before.kept[id]"
        body = self.body(line).replace(
            "exists before.items[id]",
            "exists before.items[id] and exists before.kept[id]",
        )
        same, other = {"1": {"tag": "a"}}, {"1": {"tag": "z"}}
        self.assertEqual(verdict(body, {"id": 1}, ONE, kept=(same, same)), CONFORMS)
        self.assertEqual(
            verdict(body, {"id": 1}, ONE, kept=(other, other)), [("mismatch", line)]
        )

    def test_a_host_value_of_a_record_compares_fields(self):
        # A host value of an entity refers to a record before the event.
        changed = 'after.items[id] == before.items[id] with (tag: "z")'
        for line in (
            "(original == after.items[id]) and true",
            "not (original != after.items[id])",
            "original == after.items[id]",
        ):
            with self.subTest(line):
                body = self.body(f"{changed}\n        {line}")
                self.assertEqual(
                    verdict(
                        body,
                        {"id": 1},
                        CHANGED,
                        extra="host original: Item\n\n",
                        host={"original": 1},
                    ),
                    [("mismatch", line)],
                )
        body = self.body(
            f"{changed}\n        (original == after.items[2]) and true"
        ).replace(
            "exists before.items[id]",
            "exists before.items[id] and exists before.items[2]",
        )
        self.assertEqual(
            verdict(
                body,
                {"id": 1},
                CHANGED,
                extra="host original: Item\n\n",
                host={"original": 2},
            ),
            CONFORMS,
        )


class Sets(unittest.TestCase):
    BODY = """\
event test(tag: text) by staff:
    requires:
        tag != ""  else bad
    ensures:
        missing after.items[0]
        {i in after.items where i.tag != tag} == {i in before.items where i.tag != tag}
"""
    LINE = "{i in after.items where i.tag != tag} == {i in before.items where i.tag != tag}"

    def test_the_same_records_conform(self):
        self.assertEqual(verdict(self.BODY, {"tag": "a"}, ONE), CONFORMS)

    def test_a_change_inside_the_filter_of_neither_side_keeps_the_frame(self):
        self.assertEqual(verdict(self.BODY, {"tag": "a"}, {"2": {"tag": "b"}}), [FRAME])

    def test_a_record_that_goes_or_comes_is_a_mismatch(self):
        broken = [FRAME, ("mismatch", self.LINE)]
        self.assertEqual(verdict(self.BODY, {"tag": "a"}, {"1": {"tag": "a"}}), broken)
        self.assertEqual(
            verdict(self.BODY, {"tag": "a"}, {**ONE, "3": {"tag": "c"}}), broken
        )

    def test_a_field_that_changes_with_the_same_identity_is_a_mismatch(self):
        body = self.BODY.replace("i.tag != tag", "i.id != 9")
        line = self.LINE.replace("i.tag != tag", "i.id != 9")
        self.assertEqual(
            verdict(body, {"tag": "a"}, CHANGED), [FRAME, ("mismatch", line)]
        )

    def test_not_equal_sets(self):
        body = """\
event test(tag: text) by staff:
    requires:
        tag != ""  else bad
    ensures:
        missing after.items[0]
        after.items != before.items
"""
        self.assertEqual(
            verdict(body, {"tag": "a"}, ONE),
            [("mismatch", "after.items != before.items")],
        )
        self.assertEqual(verdict(body, {"tag": "a"}, {"1": {"tag": "a"}}), [FRAME])

    def test_two_sets_of_two_states_do_not_lower(self):
        source = """\
event test() by staff:
    requires:
        true  else bad
    ensures:
        {i in after.items where i.id > 0} == {l in after.logs where l.id > 0}
"""
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(CompileError, "cannot compare"),
        ):
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL + source))
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), "test", transition=True)

    def test_two_sets_in_a_requirement_do_not_lower(self):
        source = """\
event test() by staff:
    requires:
        {i in before.items where i.id > 0} == {i in before.items where i.id > 1}  else bad
"""
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(CompileError, "lowers only in `ensures`"),
        ):
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL + source))
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), "test")


class ResponseLists(unittest.TestCase):
    BODY = """\
event test(limit: int) by staff:
    returns:
        picked: list[Picked]
    requires:
        limit >= 0  else bad
    ensures:
        count(picked) <= limit
        all p in picked:
            exists before.items[p.item_id]
            when exists before.items[p.item_id]:
                after.items[p.item_id] == before.items[p.item_id] with (tag: p.tag)
"""
    FIELD = "picked: list[Picked]"
    COUNT = "count(picked) <= limit"
    EXISTS = "exists before.items[p.item_id]"
    RECORD = "after.items[p.item_id] == before.items[p.item_id] with (tag: p.tag)"

    def pick(self, *items) -> dict:
        return {"picked": [{"item_id": i, "tag": t} for i, t in items]}

    def test_each_item_constrains_its_record(self):
        after = {"1": {"tag": "z"}, "2": {"tag": "b"}}
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, after, self.pick((1, "z"))), CONFORMS
        )
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, ONE, self.pick((1, "z"))),
            [("mismatch", self.RECORD)],
        )
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, ONE, self.pick((9, "z"))),
            [("mismatch", self.EXISTS)],
        )

    def test_its_length_counts_each_item(self):
        self.assertEqual(verdict(self.BODY, {"limit": 0}, ONE, self.pick()), CONFORMS)
        after = {"1": {"tag": "z"}, "2": {"tag": "b"}}
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, after, self.pick((1, "z"), (1, "z"))),
            [("mismatch", self.COUNT)],
        )

    def test_an_empty_list_is_not_a_missing_one(self):
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, ONE, {"picked": []}), CONFORMS
        )
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, ONE), [("mismatch", self.FIELD)]
        )

    def test_a_refused_attempt_holds_none(self):
        self.assertEqual(
            verdict(self.BODY, {"limit": 1}, ONE, {"picked": []}, actor=None),
            [("mismatch", self.FIELD)],
        )
        self.assertEqual(verdict(self.BODY, {"limit": 1}, ONE, actor=None), CONFORMS)

    def test_a_snapshot_checks_each_item(self):
        for response, needle in (
            ({"picked": "a"}, "must be a list"),
            ({"picked": ["a"]}, "must be a table"),
            ({"picked": [{"item_id": 1}]}, r"picked\[0\]\.tag is required"),
            ({"picked": [{"item_id": 1, "tag": "a", "x": 1}]}, "has no field x"),
            ({"picked": [{"item_id": "a", "tag": "a"}]}, "must be an integer"),
        ):
            with self.subTest(needle), self.assertRaisesRegex(SnapshotError, needle):
                verdict(self.BODY, {"limit": 1}, ONE, response)

    def test_an_optional_field_of_an_item_may_be_left_out_and_reads_as_missing(self):
        body = """\
event test() by staff:
    returns:
        picked: list[Picked]
    requires:
        true  else bad
    ensures:
        all p in picked:
            exists p.note
"""
        with_note = {"picked": [{"item_id": 1, "tag": "a", "note": "n"}]}
        without = {"picked": [{"item_id": 1, "tag": "a"}]}
        self.assertEqual(verdict(body, {}, ONE, with_note), CONFORMS)
        self.assertEqual(
            verdict(body, {}, ONE, without), [("mismatch", "exists p.note")]
        )

    def test_the_refinements_of_an_items_fields_bind_it(self):
        body = """\
event test() by staff:
    returns:
        picked: list[Bounded]
    requires:
        true  else bad
"""
        good = {"picked": [{"item_id": 1, "tag": "a"}]}
        bad = {"picked": [{"item_id": -1, "tag": "a"}]}
        self.assertEqual(verdict(body, {}, ONE, good), CONFORMS)
        self.assertEqual(
            verdict(body, {}, ONE, bad),
            [("mismatch", "item_id: int where value > 0 else bad")],
        )

    def test_the_rules_of_an_item_bind_it(self):
        body = """\
struct Ruled:
    a: int
    requires:
        a > 0  else bad

event test() by staff:
    returns:
        picked: list[Ruled]
    requires:
        true  else bad
"""
        self.assertEqual(verdict(body, {}, ONE, {"picked": [{"a": 1}]}), CONFORMS)
        self.assertEqual(
            verdict(body, {}, ONE, {"picked": [{"a": 1}, {"a": 0}]}),
            [("mismatch", "a > 0  else bad")],
        )

    def test_other_lists_do_not_lower(self):
        source = """\
event test() by staff:
    returns:
        picked: list[text]
    requires:
        true  else bad
"""
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(CompileError, "only a required list of structures"),
        ):
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL + source))
            schema = Schema(application.load(str(path)))
            asked.event(Prepared(schema), "test", transition=True)


if __name__ == "__main__":
    unittest.main()


Z_ONE = {"1": {"tag": "z"}, "2": {"tag": "b"}}


class RecordResponses(unittest.TestCase):
    """A response field of a record, or of a set of records, holds them whole: the
    check compares every field, not only the identity."""

    COMPUTED = """\
event test(id: int) by staff:
    returns:
        item: Item = before.items[id] with (tag: "z")
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == item
"""
    LINE = 'item: Item = before.items[id] with (tag: "z")'

    def test_a_computed_record_is_compared_field_by_field(self):
        good = {"item": {"id": 1, "tag": "z"}}
        self.assertEqual(verdict(self.COMPUTED, {"id": 1}, Z_ONE, good), CONFORMS)
        for wrong in ({"item": {"id": 1, "tag": "a"}}, {"item": {"id": 2, "tag": "z"}}):
            with self.subTest(wrong):
                self.assertEqual(
                    verdict(self.COMPUTED, {"id": 1}, Z_ONE, wrong),
                    [("mismatch", self.LINE)],
                )

    def test_a_required_record_is_in_the_response(self):
        self.assertEqual(
            verdict(self.COMPUTED, {"id": 1}, Z_ONE, {}),
            [("mismatch", self.LINE)],
        )

    def test_a_record_lists_its_identity(self):
        with self.assertRaisesRegex(SnapshotError, "response.item.id is required"):
            verdict(self.COMPUTED, {"id": 1}, Z_ONE, {"item": {"tag": "z"}})

    def test_a_computed_set_of_records_is_compared_record_by_record(self):
        body = """\
event test() by staff:
    returns:
        found: set[Item] = {i in before.items where i.tag != "b"}
    requires:
        true  else bad
    ensures:
        after.items == before.items
"""
        line = 'found: set[Item] = {i in before.items where i.tag != "b"}'
        good = {"found": {"1": {"tag": "a"}}}
        self.assertEqual(verdict(body, {}, ONE, good), CONFORMS)
        for wrong in (
            {"found": {}},
            {"found": {"1": {"tag": "z"}}},
            {"found": ONE},
        ):
            with self.subTest(wrong):
                self.assertEqual(verdict(body, {}, ONE, wrong), [("mismatch", line)])

    def test_a_chosen_record_checked_against_the_state_after(self):
        body = """\
event test(id: int) by staff:
    returns:
        item: Item
    requires:
        exists before.items[id]  else bad
    ensures:
        after.items[id] == before.items[id] with (tag: "z")
        item == after.items[id]
"""
        good = {"item": {"id": 1, "tag": "z"}}
        self.assertEqual(verdict(body, {"id": 1}, Z_ONE, good), CONFORMS)
        self.assertEqual(
            verdict(body, {"id": 1}, Z_ONE, {"item": {"id": 1, "tag": "a"}}),
            [("mismatch", "item == after.items[id]")],
        )

    def test_a_computed_record_read_in_ensures_is_a_copy(self):
        body = """\
event test(id: int) by staff:
    returns:
        item: Item = before.items[id]
    requires:
        exists before.items[id]  else bad
    ensures:
        item == after.items[id]
"""
        held = {"item": {"id": 1, "tag": "a"}}
        self.assertEqual(verdict(body, {"id": 1}, ONE, held), CONFORMS)
        self.assertEqual(
            verdict(body, {"id": 1}, Z_ONE, held),
            [("mismatch", "item == after.items[id]")],
        )

    def test_the_admission_of_a_computed_record_that_no_state_holds_lowers(self):
        body = """\
entity Ticket:
    id: int identity
    tag: text

event test(id: int) by staff:
    returns:
        ticket: Ticket = Ticket(id: id, tag: "a")
    requires:
        id > 0  else bad
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.vard"
            path.write_text(model_file(MODEL + body))
            schema = Schema(application.load(str(path)))
            # The admission has a tree, which no line of it refuses.
            self.assertTrue(asked.event(Prepared(schema), "test").sites)

    CHOICE = """\
event test(id: int) by staff:
    returns:
        item: Item
    requires:
        exists before.items[id]  else bad
    ensures:
        when exists after.items[id]:
            (if id > 0 then item else item) == after.items[id]
"""

    def test_a_choice_between_copies_is_a_copy(self):
        line = "(if id > 0 then item else item) == after.items[id]"
        good = {"item": {"id": 1, "tag": "a"}}
        self.assertEqual(verdict(self.CHOICE, {"id": 1}, ONE, good), CONFORMS)
        self.assertEqual(
            verdict(self.CHOICE, {"id": 1}, ONE, {"item": {"id": 1, "tag": "z"}}),
            [("mismatch", line)],
        )

    def test_a_choice_between_a_copy_and_a_stored_record(self):
        body = self.CHOICE.replace("else item)", "else before.items[id])")
        line = "(if id > 0 then item else before.items[id]) == after.items[id]"
        # The key 1 chooses the record of the response, which holds another tag than the record after.
        other = {"item": {"id": 1, "tag": "z"}}
        self.assertEqual(verdict(body, {"id": 1}, ONE, other), [("mismatch", line)])
        good = {"item": {"id": 1, "tag": "a"}}
        self.assertEqual(verdict(body, {"id": 1}, ONE, good), CONFORMS)
        # With `id < 0` the same key chooses the stored record.
        stored = body.replace("if id > 0 then item", "if id < 0 then item")
        line = "(if id < 0 then item else before.items[id]) == after.items[id]"
        self.assertEqual(verdict(stored, {"id": 1}, ONE, other), CONFORMS)
        changed = {"1": {"tag": "c"}, "2": {"tag": "b"}}
        self.assertEqual(
            verdict(stored, {"id": 1}, changed, good, before=ONE)[-1],
            ("mismatch", line),
        )

    def test_a_set_of_records_is_given_only_when_admitted(self):
        body = """\
event test() by staff:
    returns:
        found: set[Item]
    requires:
        true  else bad
    ensures:
        after.items == before.items
"""
        self.assertEqual(verdict(body, {}, ONE, {"found": {}}), CONFORMS)
        self.assertEqual(verdict(body, {}, ONE, {}), [("mismatch", "found: set[Item]")])
        self.assertEqual(
            verdict(body, {}, ONE, {"found": {}}, actor=None),
            [("mismatch", "found: set[Item]")],
        )
        computed = body.replace("found: set[Item]", "found: set[Item] = {}")
        self.assertEqual(verdict(computed, {}, ONE, {"found": {}}), CONFORMS)
        self.assertEqual(
            verdict(computed, {}, ONE, {}), [("mismatch", "found: set[Item] = {}")]
        )

    def test_a_chosen_set_of_records_checked_against_the_state_after(self):
        body = """\
event test() by staff:
    returns:
        found: set[Item]
    requires:
        true  else bad
    ensures:
        after.items == before.items
        found == {i in after.items where i.tag == "a"}
"""
        good = {"found": {"1": {"tag": "a"}}}
        self.assertEqual(verdict(body, {}, ONE, good), CONFORMS)
        self.assertEqual(
            verdict(body, {}, ONE, {"found": ONE}),
            [("mismatch", 'found == {i in after.items where i.tag == "a"}')],
        )


class WholeStatesUnderWhen(unittest.TestCase):
    """A postcondition on a whole state under `when` applies where the `when` holds;
    where no such postcondition applies, the frame keeps the state."""

    BRANCHES = """\
event test(tag: text) by staff:
    requires:
        tag != ""  else bad
    ensures:
        when tag == "clear":
            after.items == {}
        when tag == "keep":
            after.items == before.items
"""

    def test_the_branch_that_holds_states_the_state(self):
        self.assertEqual(verdict(self.BRANCHES, {"tag": "clear"}, {}), CONFORMS)
        self.assertEqual(
            verdict(self.BRANCHES, {"tag": "clear"}, ONE),
            [("mismatch", "after.items == {}")],
        )
        self.assertEqual(verdict(self.BRANCHES, {"tag": "keep"}, ONE), CONFORMS)
        self.assertEqual(
            verdict(self.BRANCHES, {"tag": "keep"}, {}),
            [("mismatch", "after.items == before.items")],
        )

    def test_where_no_branch_holds_the_frame_keeps_the_state(self):
        self.assertEqual(verdict(self.BRANCHES, {"tag": "other"}, ONE), CONFORMS)
        for after in ({}, {"1": {"tag": "z"}, "2": {"tag": "b"}}):
            with self.subTest(after):
                self.assertEqual(
                    verdict(self.BRANCHES, {"tag": "other"}, after),
                    [("mismatch", "state items: set[Item]")],
                )

    def test_a_whole_state_under_all_does_not_lower(self):
        body = """\
event test(ids: list[int]) by staff:
    requires:
        count(ids) >= 0  else bad
    ensures:
        all id in ids:
            after.items == {i in before.items where i.id == id}
"""
        with self.assertRaisesRegex(
            CompileError, "a postcondition on all of items under `all` does not lower"
        ):
            verdict(body, {"ids": [1, 2]}, ONE)

    def test_if_as_the_state_after_is_two_branches(self):
        body = """\
event test(tag: text) by staff:
    requires:
        tag != ""  else bad
    ensures:
        after.items == (if tag == "a" then {i in before.items where i.tag == "a"} else before.items)
"""
        line = (
            'after.items == (if tag == "a" then {i in before.items where i.tag == "a"}'
            " else before.items)"
        )
        just_a = {"1": {"tag": "a"}}
        self.assertEqual(verdict(body, {"tag": "a"}, just_a), CONFORMS)
        self.assertEqual(verdict(body, {"tag": "a"}, ONE), [("mismatch", line)])
        self.assertEqual(verdict(body, {"tag": "b"}, ONE), CONFORMS)
        self.assertEqual(verdict(body, {"tag": "b"}, just_a), [("mismatch", line)])
