"""Write the React code of a project's interface (`vard generate react`).

The plugin's table of `vard.toml` names the folder to write into, and the paths that the
generated imports write for the application's modules:

    [plugins.react]
    out = "src/generated"
    parts = "@/parts"
    actions = "@/actions"
    connection = "@/connection"

The generator reads the elements that the files of `[project]` write. It walks them
and knows nothing of how an element looks or behaves: a slot's type in the description
decides where the slot goes in the code.

- A slot with a value becomes a prop, named as the slot in camelCase. A text with
  insertions is a template, where the names that it reads are in scope.
- A slot that holds elements becomes nested parts. The elements of the main slot are
  the part's children. Those of another slot stand in a slot part, named by the kind
  and the slot, as `TableToolbar`. A slot part whose lines read the item that the
  kind exposes, as the row of a table, takes a function of the item.
- A `bool` slot marked `variant` chooses the part: the part is named by the kind and
  each marked slot that the element sets to `true`, as `FormDialog`.
- A slot of type `event` becomes a function that sends the event, and the reactions
  of the element become handlers beside it.
- A page's parameters come from its path. Each read of the page takes them, each
  event goes with them, and each declared element below the page takes them.
- A page opens by its path, which `routes.ts` gives from the page's parameters:
  `open` with a page navigates to it, and a slot marked `reference` that names a
  page gives its part the path.
- The frame of the application, `app`, stands around every page: its route has no
  path, the pages' routes are its children, and its part holds the page that the
  router shows. When no page has the path `/`, `/` redirects to the frame's home.

The application writes one component for each part, to the props that `parts.ts`
describes, one function for each action, to the types of `actions.ts`, and its
connection to its server, to the types of `connection.ts`. README.md says what each
generated file holds.

The generator knows five words of `WebUI`, the description of `webui/web_ui.vard`:
the kind `page`, its slot `path`, the action `open`, the kind `app`, and its slot
`home`. An interface is written with
the kinds of `WebUI`, with their specializations, or with the kinds of a description
that refines `WebUI`.

What the generator does not map is a problem with its place, and the command then writes
no file, so that no part of an interface is left out in silence. README.md lists what
it maps.
"""

from __future__ import annotations

import json
import re
from collections.abc import Generator, Iterable, Iterator
from dataclasses import dataclass, field

from vard.plugin import (
    Absent,
    Action,
    Child,
    Code,
    Element,
    Event,
    Field,
    FieldValue,
    Flag,
    HostValue,
    Input,
    InputValue,
    InsertedText,
    Interface,
    Kind,
    LabelValue,
    NameValue,
    Parameter,
    Placed,
    Plugin,
    Problem,
    Project,
    Ran,
    Reaction,
    Record,
    Sent,
    Slot,
    SlotType,
    SortKey,
    StateValue,
    Text,
    Type,
    Unmapped,
    Unread,
    Value,
)

# The description that the generator serves, as the project's imports name its file,
# and the five words of it that the structure of the code needs.
DESCRIPTION = "WebUI"
DESCRIPTION_FILE = "webui/web_ui.vard"
PAGE = "page"
PATH = "path"
OPEN = "open"
APP = "app"
HOME = "home"

SETTINGS = ("out", "parts", "actions", "connection")
# The modules that the generator writes beside the modules of the declared elements.
FIXED = ("routes", "model", "events", "connection", "parts", "actions")
# The types that model.ts always declares.
MODEL_TYPES = ("Label", "FieldType", "Field", "Input", "SortKey")

RESERVED = frozenset(
    [
        "arguments",
        "await",
        "break",
        "case",
        "catch",
        "class",
        "const",
        "continue",
        "debugger",
        "default",
        "delete",
        "do",
        "else",
        "enum",
        "eval",
        "export",
        "extends",
        "false",
        "finally",
        "for",
        "function",
        "if",
        "implements",
        "import",
        "in",
        "instanceof",
        "interface",
        "let",
        "new",
        "null",
        "package",
        "private",
        "protected",
        "public",
        "return",
        "static",
        "super",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "undefined",
        "var",
        "void",
        "while",
        "with",
        "yield",
    ]
)

# The names of the language that the generated code reads as values.
VALUES = frozenset(["Promise"])
# The names that no generated type may take: TypeScript's own types, and the types
# of the language that the generated code reads.
TYPES = frozenset(
    [
        "Partial",
        "Promise",
        "any",
        "bigint",
        "boolean",
        "never",
        "number",
        "object",
        "string",
        "symbol",
        "unknown",
    ]
)
# The prop that React keeps for itself: a part never receives it.
REACT_PROPS = frozenset(["key"])
# The names that connection.ts declares or imports beside the records' types.
CONNECTION_NAMES = frozenset(
    ["Beside", "Events", "Loaded", "Outcome", "Pages", "Reads", "Send"]
)
# The names that parts.ts imports or gives a part beside its record.
PARTS_NAMES = frozenset(["Event", "Events", "ReactNode"])

# The order of a module's imports: packages, the application's modules, and the
# generated modules.
PACKAGE, APPLICATION, GENERATED = 0, 1, 2

# A text that a JSX attribute holds between double quotes as it is: one without a
# quote, an `&`, a backslash, a control character, or a line or paragraph separator.
SEPARATORS = chr(0x2028) + chr(0x2029)
PLAIN = re.compile(r'[^"&\\\x00-\x1f\x7f' + SEPARATORS + "]*")

EMPTY = "{ readonly [name: string]: never }"


def pascal(name: str) -> str:
    """A name in PascalCase: `on_click` is `OnClick`, and `FormDialog` stays."""
    return "".join(part[:1].upper() + part[1:] for part in name.split("_"))


def camel(name: str) -> str:
    """A name in camelCase: `on_click` is `onClick`."""
    made = pascal(name)
    return made[:1].lower() + made[1:]


def kebab(name: str) -> str:
    """A name in kebab-case: `FormDialog` and `form_dialog` are `form-dialog`."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).replace("_", "-").lower()


def js(text: str) -> str:
    """A text as a string of the generated code. A line or paragraph separator is
    written as its escape, so that the code holds no character that cannot be
    seen."""
    made = json.dumps(text, ensure_ascii=False)
    for separator in SEPARATORS:
        made = made.replace(separator, f"\\u{ord(separator):04x}")
    return made


def listing(names: Iterable[str]) -> str:
    """Names in a sentence: `a`, `a and b`, or `a, b, and c`."""
    found = sorted(set(names))
    if len(found) < 3:
        return " and ".join(found)
    return f"{', '.join(found[:-1])}, and {found[-1]}"


@dataclass(frozen=True)
class Settings:
    out: str
    parts: str
    actions: str
    connection: str


@dataclass(frozen=True)
class Bound:
    """A name in scope where the generator writes a value: the code that reads it and
    its type. local says that the markup binds the name, as the row of a table.
    patch is the input whose draft the name holds, which has no code of its own.
    of is the entity or struct of the item that the name holds where no markup binds
    it, as the row of a table in the lines of its columns: the name has no code
    there, and a field of it is a field of the record."""

    code: str
    type: Type | None = None
    local: bool = False
    patch: Input | None = None
    of: Record | None = None


Scope = dict[str, Bound]


@dataclass(frozen=True)
class Read:
    """What a page reads from the server: a state, or a value of the host."""

    name: str
    value: StateValue | HostValue


@dataclass
class Render:
    """A function of an item that gives markup: the children of a slot part whose
    lines read the item."""

    taken: str
    children: list[Jsx | str] = field(default_factory=list)

    def lines(self, depth: int) -> list[str]:
        pad = "  " * depth
        found = [f"{pad}{{({self.taken}) => (", f"{pad}  <>"]
        for child in self.children:
            if isinstance(child, Jsx):
                found.extend(child.lines(depth + 2))
            else:
                found.append(f"{pad}    {child}")
        return [*found, f"{pad}  </>", f"{pad})}}"]


@dataclass
class Jsx:
    """One part in the generated markup: its name, its attributes, and its children,
    each a part, a function that gives parts, or a line of code."""

    tag: str
    attributes: list[str] = field(default_factory=list)
    children: list[Jsx | Render | str] = field(default_factory=list)
    # The place that gives each prop.
    given: dict[str, tuple[str, int]] = field(default_factory=dict)

    def lines(self, depth: int) -> list[str]:
        pad = "  " * depth
        opening = " ".join([self.tag, *self.attributes])
        if not self.children:
            return [f"{pad}<{opening} />"]
        found = [f"{pad}<{opening}>"]
        for child in self.children:
            if isinstance(child, str):
                found.append(f"{pad}  {child}")
            else:
                found.extend(child.lines(depth + 1))
        found.append(f"{pad}</{self.tag}>")
        return found


class Imports:
    """The imports of one generated module."""

    def __init__(self) -> None:
        # By the group and the path of a module: each name, and whether the module
        # reads it as a type only.
        self.found: dict[tuple[int, str], dict[str, bool]] = {}

    def add(self, group: int, module: str, name: str, type_only: bool = False) -> None:
        names = self.found.setdefault((group, module), {})
        names[name] = names.get(name, True) and type_only

    def lines(self) -> list[str]:
        found = []
        for (_, module), names in sorted(self.found.items()):
            values = sorted(name for name, type_only in names.items() if not type_only)
            types = sorted(name for name, type_only in names.items() if type_only)
            if not values:
                found.append(f"import type {{ {', '.join(types)} }} from {js(module)};")
                continue
            listed = [*values, *(f"type {name}" for name in types)]
            found.append(f"import {{ {', '.join(listed)} }} from {js(module)};")
        return found


@dataclass
class Prop:
    """A prop of a part: its type, whether its slot may be left out, the elements that
    give it, and its place among the part's props."""

    type: str
    optional: bool
    order: tuple[int, int]
    file: str
    line: int
    # What gives the prop: a slot's name, with what of the slot it is.
    source: tuple[str, int] = ("", 0)
    users: set[int] = field(default_factory=set)


@dataclass
class Part:
    """A part: a component that the application writes. origin says what names it,
    record is the name of its type parameter for a record, and event says that it has
    a type parameter for an event. item is the name of the item that its children
    are a function of, for a slot part whose lines read the item."""

    name: str
    origin: str
    record: str
    item: str = ""
    props: dict[str, Prop] = field(default_factory=dict)
    users: set[int] = field(default_factory=set)
    generic: bool = False
    event: bool = False
    # The elements that give children, and those that give them in a slot that the
    # description does not let an element leave out.
    children: set[int] = field(default_factory=set)
    required: set[int] = field(default_factory=set)


class Module:
    """One generated module of a declared element, while it is written."""

    def __init__(self, writer: Writer, top: Element):
        self.w = writer
        self.top = top
        self.imports = Imports()
        self.constants: dict[str, str] = {}
        # The name that each constant was asked under, and how many took each name.
        self.based: dict[str, str] = {}
        self.numbers: dict[str, int] = {}
        self.names: dict[str, str] = {}
        self.opened: list[Element] = []
        self.functions: list[list[str]] = []
        self.sends = False
        self.navigates = False
        # The page with parameters that the declared element stands on.
        self.page: Element | None = None
        # Whether the code of the component reads the parameters of that page.
        self.paged = False

    def claim(self, name: str, what: str, line: int, typed: bool = False) -> None:
        """Take a name of the module for one thing. A name that two things take, and a
        name that the language keeps, are problems. typed says that the name is
        that of a type."""
        if _kept(name, typed):
            self.w.report(
                self.top.file,
                line,
                f"{what} takes the name `{name}` in the generated code, which the "
                "language keeps for itself",
            )
        taken = self.names.setdefault(name, what)
        if taken != what:
            self.w.report(
                self.top.file,
                line,
                f"{what} and {taken} both take the name `{name}` in the generated "
                f"file of {self.top.name}",
            )

    def use(self, group: int, module: str, name: str, type_only: bool = False) -> None:
        what = f"the import of {name} from {js(module)}"
        self.claim(name, what, self.top.line, type_only)
        self.imports.add(group, module, name, type_only)

    def model(self, names: Iterable[str]) -> None:
        """Read the types of records from the generated model."""
        for name in names:
            self.use(GENERATED, "./model", name, True)

    def unique(self, name: str, what: str, line: int) -> str:
        """A name of the module for one of several things that would take one name:
        the first keeps the name, and each later one takes it with a number."""
        count = self.numbers.get(name, 0) + 1
        self.numbers[name] = count
        made = name if count == 1 else f"{name}{count}"
        self.claim(made, what, line)
        return made

    def constant(self, name: str, text: str, what: str, line: int) -> str:
        """A constant value of a slot, which stands outside the component. Two slots
        that give one value under one name share the constant."""
        for made, held in self.constants.items():
            if self.based[made] == name and held == text:
                return made
        made = self.unique(name, f"the value of {what} on line {line}", line)
        self.constants[made] = text
        self.based[made] = name
        return made

    def open(self, target: Element, given: list[str], line: int) -> str:
        """The code that opens a declared element, which this module then writes.
        given holds each argument of the element under its parameter's name."""
        if not self.opened:
            self.use(PACKAGE, "react", "useState")
            for name in ("opened", "setOpened", "close"):
                self.claim(name, "the element that is open", line)
        if all(found is not target for found in self.opened):
            self.opened.append(target)
        self.w.opening.setdefault(target.id, (self.top.file, line))
        held = ", ".join([f"element: {js(target.name or '')}", *given])
        return f"setOpened({{ {held} }})"


class Writer:
    def __init__(self, ui: Interface, settings: Settings):
        self.ui = ui
        self.s = settings
        self.problems: dict[tuple[str, int, str], None] = {}
        self.parts: dict[str, Part] = {}
        self.records: dict[str, Record] = {}
        self.described: dict[str, set[str]] = {}
        self.keyed: set[str] = set()
        self.inputs: dict[str, Input] = {}
        self.states: dict[str, Read] = {}
        # The first event of each name that the generated code sends, the other
        # events of those names, each of which agrees with the first, and the first
        # code of each name, with the event that reports it.
        self.events: dict[str, Event] = {}
        self.agreeing: list[Event] = []
        self.reported: dict[str, tuple[Code, Event]] = {}
        # The type of each field of each record, and what each event and each code
        # takes and answers, as the generated code writes them, with the records
        # that the events' types read.
        self.fields: dict[tuple[str, str], str] = {}
        self.waiting: list[tuple[Record, Iterator[Field]]] = []
        self.signatures: dict[str, tuple[str, str]] = {}
        self.codes: dict[str, str] = {}
        self.sent: set[str] = set()
        # The pages that each declared element stands on, the pages that read each
        # read, and whether each description refines the one that the generator
        # serves.
        self.standing: dict[int, list[Element]] = {}
        self.readers: dict[str, list[Element]] = {}
        self.refining: dict[tuple[str, str], bool] = {}
        self.actions: dict[str, Action] = {}
        # Where a line first opens each declared element, and the declared element
        # whose lines first place it.
        self.opening: dict[int, tuple[str, int]] = {}
        self.placing: dict[int, Element] = {}
        self.reading: dict[int, list[Read]] = {}

    def report(self, file: str, line: int, message: str) -> None:
        self.problems.setdefault((file, line, message))

    def give(self, made: Jsx, name: str, code: str, file: str, line: int) -> None:
        """Give a part a prop. One that React keeps for itself is a problem, and so
        is one that two places give."""
        if name in REACT_PROPS:
            self.report(
                file,
                line,
                f"the part {made.tag} would take the prop `{name}`, which React "
                "keeps for itself",
            )
            return
        if name in made.given:
            first, at = made.given[name]
            self.report(
                file,
                line,
                f"the part {made.tag} takes the prop `{name}` twice: here, and on "
                f"line {at} of {self.ui.path(first)}",
            )
            return
        made.given[name] = (file, line)
        made.attributes.append(code)

    # The words of the description that the generator knows

    def served(self, kind: Kind) -> bool:
        """Whether a kind is one of `WebUI`, a specialization of one, or a kind of a
        description that refines `WebUI`."""
        home = kind.root.description
        key = (home.file, home.name)
        if key not in self.refining:
            found, at = False, home
            while at is not None and not found:
                found = self.webui(at.name, at.file)
                at = self.ui.base(at)
            self.refining[key] = found
        return self.refining[key]

    def webui(self, name: str, file: str) -> bool:
        return name == DESCRIPTION and self.ui.source(file) == DESCRIPTION_FILE

    def page(self, element: Element) -> bool:
        root = element.kind.root
        home = root.description
        return root.name == PAGE and self.webui(home.name, home.file)

    def frame(self, element: Element) -> bool:
        """Whether an element is the frame of the application, around every page."""
        root = element.kind.root
        home = root.description
        return root.name == APP and self.webui(home.name, home.file)

    def opens(self, action: Action) -> bool:
        home = action.description
        return action.name == OPEN and self.webui(home.name, home.file)

    # The files

    def files(self) -> dict[str, str]:
        declared = [e for e in self.ui.declared if e.parent is None]
        for element in declared:
            self.note(element)
        pages = [e for e in declared if self.page(e)]
        frames = [e for e in declared if self.frame(e)]
        # A frame that a line writes inside another element is no frame of the routes.
        for inner in self.ui.elements:
            if inner.parent is not None and self.frame(inner):
                self.report(
                    inner.file,
                    inner.line,
                    f"a frame stands inside {inner.parent.name or inner.parent.kind.name}; "
                    "the generator maps a frame declared at the top of a file, around "
                    "every page",
                )
        for extra in frames[1:]:
            self.report(
                extra.file,
                extra.line,
                f"{extra.name} is a second frame, after {frames[0].name}; the "
                "generator maps one frame of an application",
            )
        for page in pages:
            for element in self.reached(page, {}):
                self.standing.setdefault(element.id, []).append(page)
            for read in self.reads(page):
                self.readers.setdefault(read.name, []).append(page)
        modules = {kebab(pascal(e.name or "")): e for e in declared}
        self.names(declared)
        found = {f"{name}.tsx": self.module(top) for name, top in modules.items()}
        fixed = {
            "routes.ts": self.routes(pages, frames[0] if frames else None),
            "model.ts": self.model(),
            "events.ts": self.events_file(),
            "connection.ts": self.connection(),
            "parts.ts": self.parts_file(),
            "actions.ts": self.actions_file(),
        }
        for target, (file, line) in self.opening.items():
            if target in self.placing:
                top = self.placing[target]
                self.report(
                    file,
                    line,
                    f"a line opens this element, and a line of {top.name}, in "
                    f"{self.ui.path(top.file)}, places it; the generator maps an "
                    "element that lines only open or only place",
                )
        if self.problems:
            raise Unmapped([Problem(*place) for place in sorted(self.problems)])
        return {
            f"{self.s.out}/{name}": text for name, text in {**found, **fixed}.items()
        }

    def names(self, declared: list[Element]) -> None:
        """Two declared elements whose modules take one name are a problem, and so is
        one that takes the name of a module that the generator writes."""
        taken: dict[str, Element] = {}
        for element in declared:
            name = kebab(pascal(element.name or ""))
            if name in FIXED:
                self.report(
                    element.file,
                    element.line,
                    f"{element.name} takes the name of the generated file {name}.ts",
                )
            first = taken.setdefault(name, element)
            if first is not element:
                self.report(
                    element.file,
                    element.line,
                    f"{element.name} and {first.name} both take the generated file "
                    f"{name}.tsx",
                )

    def header(self, files: Iterable[str], of: str = "") -> str:
        """The first line of a generated file: the files of the project that its text
        comes from. A file that a source gives is not named."""
        own = [self.ui.path(file) for file in files if self.ui.source(file) is None]
        return f"// Generated by vard from {listing(own)}{of}. Do not edit."

    def written(self) -> set[str]:
        """The files that write the interface's elements."""
        return {element.file for element in self.ui.elements} or set(self.ui.files)

    # What a declared element reads, opens, and places

    def tree(self, top: Element) -> list[Element]:
        """A declared element and the elements that its lines write in its slots."""
        found = [top]
        for values in top.slots.values():
            for value in values:
                if isinstance(value, Child):
                    found.extend(self.tree(value.element))
        return found

    def note(self, top: Element) -> None:
        """Note the declared elements that the lines of one place."""
        for element in self.tree(top):
            for values in element.slots.values():
                for value in values:
                    if isinstance(value, Placed):
                        self.placing.setdefault(value.element.id, top)

    def reached(self, top: Element, seen: dict[int, Element]) -> list[Element]:
        """A declared element and those that its lines place or open, at any depth."""
        # Elements may place one another through any number of declarations, so a
        # stack holds, for each element on the way, those that it has yet to reach,
        # and the element on top goes first, in the order of calls inside one another.
        if top.id in seen:
            return list(seen.values())
        seen[top.id] = top
        waiting = [self.further(top)]
        while waiting:
            other = next(waiting[-1], None)
            if other is None:
                waiting.pop()
            elif other.id not in seen:
                seen[other.id] = other
                waiting.append(self.further(other))
        return list(seen.values())

    def further(self, top: Element) -> Iterator[Element]:
        """The declared elements, other than pages, that the lines of one place or
        open, in the order of the lines."""
        for element in self.tree(top):
            for value in self.values(element):
                match value:
                    case Placed(element=other) | Ran(target=Element() as other):
                        if not self.page(other):
                            yield other

    def stands(self, top: Element) -> Element | None:
        """The page with parameters that a declared element stands on. An element
        that stands on several pages, one of which takes parameters, is a problem."""
        pages = self.standing.get(top.id, [])
        if not any(page.parameters for page in pages):
            return None
        if len(pages) > 1:
            self.report(
                top.file,
                top.line,
                f"{top.name} stands on the pages "
                f"{listing(page.name or '' for page in pages)}, and one of them takes "
                "parameters; the generator maps there a declared element of one page",
            )
        return pages[0]

    def reads(self, top: Element, seen: frozenset[int] = frozenset()) -> list[Read]:
        """The states and the values of the host that a declared element reads, with
        those of the declared elements that its lines place or open, in the order of
        the lines."""
        if top.id in self.reading:
            return self.reading[top.id]
        # Elements may place one another through any number of declarations, so each
        # element on the way reads in a generator of its own, which asks for the
        # reads of an element that it places and waits for them on a stack: the
        # generator on top goes first, in the order of calls inside one another.
        waiting = [self.reads_of(top, seen)]
        given: list[Read] | None = None
        while waiting:
            try:
                other, path = (
                    next(waiting[-1]) if given is None else waiting[-1].send(given)
                )
            except StopIteration as done:
                waiting.pop()
                given = done.value
                continue
            given = self.reading.get(other.id)
            if given is None:
                waiting.append(self.reads_of(other, path))
        assert given is not None
        if not seen:
            self.reading[top.id] = list(given)
        return given

    def reads_of(
        self, top: Element, seen: frozenset[int]
    ) -> Generator[tuple[Element, frozenset[int]], list[Read], list[Read]]:
        """The reads of `reads` for one element: it yields each declared element that
        its lines place or open, with the elements on the way to it, and takes that
        element's reads. An element on the way reads nothing again."""
        found: dict[str, Read] = {}
        if top.id not in seen:
            for element in self.tree(top):
                # An element of another description is one place, whatever it reads.
                if not self.served(element.kind):
                    continue
                for value in self.values(element):
                    match value:
                        case StateValue():
                            found.setdefault(
                                value.state.name, Read(value.state.name, value)
                            )
                        case HostValue():
                            found.setdefault(
                                value.host.name, Read(value.host.name, value)
                            )
                        case Placed(element=other) | Ran(target=Element() as other):
                            # A page that a line opens reads for itself.
                            if self.page(other):
                                continue
                            for read in (yield other, seen | {top.id}):
                                found.setdefault(read.name, read)
        return list(found.values())

    def values(self, element: Element) -> list[Value]:
        """Each value of an element's slots, and each action of its reactions."""
        found = [value for values in element.slots.values() for value in values]
        if any(isinstance(value, Sent) for value in found):
            for reaction in element.reactions:
                found.extend(reaction.actions)
        return found

    # A declared element's module

    def module(self, top: Element) -> str:
        m = Module(self, top)
        name = pascal(top.name or "")
        page = self.page(top)
        frame = self.frame(top)
        if frame and top.parameters:
            self.report(
                top.file,
                top.line,
                f"{top.name} takes parameters; the generator maps a frame without "
                "parameters, which every page shows",
            )
        m.page = self.stands(top)
        opened = top.id in self.opening or self.opened_later(top)
        scope: Scope = {}
        props: list[tuple[str, str]] = []
        # An element of another description is one place, whatever it takes.
        for parameter in top.parameters if self.served(top.kind) else ():
            what = f"parameter {parameter.name} of {top.name}"
            m.claim(parameter.name, what, top.line)
            if page:
                if not _plain(parameter.type):
                    self.report(
                        top.file,
                        top.line,
                        f"{what} is of type {_typed(parameter.type)}; a page's path "
                        "gives a parameter of type text",
                    )
                scope[parameter.name] = Bound(f"page.{parameter.name}", parameter.type)
            else:
                names: set[str] = set()
                typed = self.ts(parameter.type, top.file, top.line, what, names)
                m.model(names)
                props.append((parameter.name, typed))
                scope[parameter.name] = Bound(parameter.name, parameter.type)
        if m.page is not None:
            m.claim("page", "the parameters of the page", top.line)
            if not page:
                m.use(GENERATED, "./connection", "Pages", True)
                props.append(("page", f"Pages[{js(m.page.name or '')}]"))
        root = self.element(m, top, scope)
        reads = self.reads(top)
        if frame:
            # The page that the router shows stands inside the frame.
            m.use(PACKAGE, "react-router", "Outlet")
            root.children.append("<Outlet />")
            part = self.part(top)
            part.children.add(top.id)
            part.required.add(top.id)
            if reads:
                self.report(
                    top.file,
                    top.line,
                    f"{top.name} reads {listing(r.name for r in reads)}; the generator "
                    "maps a frame that reads no state and no value of the host",
                )
        shown = [self.opened(m, target) for target in m.opened]
        for read in reads:
            m.claim(read.name, _read(read), top.line)
            self.state(read)
        if opened and not page:
            m.claim("onClose", "the closing of the element", top.line)
            self.give(root, "onClose", "onClose={onClose}", top.file, top.line)
            self.prop(top, self.part(top), "onClose", "() => void", False, (10**6, 0))
        lines: list[str] = []
        taken = ", ".join([*(["page"] if m.paged else []), *(r.name for r in reads)])
        if page:
            m.claim("loader", "the page's loader", top.line)
            m.claim("Component", "the page's component", top.line)
            given = "page" if m.page else ""
            if top.parameters:
                m.claim("params", "what the router gives the page's loader", top.line)
                m.use(PACKAGE, "react-router", "LoaderFunctionArgs", True)
                held = ", ".join(p.name for p in top.parameters)
                lines += [
                    "export async function loader({ params }: LoaderFunctionArgs) {",
                    f"  const {{ {held} }} = params;",
                ]
                for parameter in top.parameters:
                    said = f"the path of {top.name} gives no {parameter.name}"
                    lines += [
                        f"  if ({parameter.name} === undefined) {{",
                        f"    throw new Error({js(said)});",
                        "  }",
                    ]
                if reads or m.paged:
                    m.use(GENERATED, "./connection", "Pages", True)
                    typed = f"Pages[{js(top.name or '')}]"
                    lines.append(f"  const page: {typed} = {{ {held} }};")
            else:
                lines.append("export async function loader() {")
            if reads:
                m.use(APPLICATION, self.s.connection, "reads")
                listed = ", ".join(r.name for r in reads)
                calls = ", ".join(f"reads.{r.name}({given})" for r in reads)
                lines.append(f"  const [{listed}] = await Promise.all([{calls}]);")
            # A page that reads nothing has a loader too, which loads nothing.
            lines += [f"  return {{ {taken} }};" if taken else "  return {};", "}", ""]
            lines.append("export function Component() {")
            if taken:
                m.use(PACKAGE, "react-router", "useLoaderData")
                lines.append(f"  const {{ {taken} }} = useLoaderData<typeof loader>();")
        elif frame:
            m.claim("Component", "the frame's component", top.line)
            lines.append("export function Component() {")
        else:
            m.claim(name, f"the component of {top.name}", top.line)
            props += [(r.name, self.loaded(m, r)) for r in reads]
            if opened:
                props.append(("onClose", "() => void"))
            # A component that does not read the page's parameters still takes them.
            unread = "page" if m.page is not None and not m.paged else None
            held = ", ".join(prop for prop, _ in props if prop != unread)
            typed = "; ".join(f"readonly {prop}: {t}" for prop, t in props)
            taking = f"{{ {held} }}" if held else "{}"
            given = f"{taking}: {{ {typed} }}" if props else ""
            lines.append(f"export function {name}({given}) {{")
        if m.sends:
            m.use(PACKAGE, "react-router", "useRevalidator")
            m.claim("revalidator", "the reload of the page's data", top.line)
            lines.append("  const revalidator = useRevalidator();")
        if m.navigates:
            lines.append("  const navigate = useNavigate();")
        functions = list(m.functions)
        if m.opened:
            choices = []
            for target in m.opened:
                held = [f"readonly element: {js(target.name or '')}"]
                for parameter in target.parameters:
                    names = set()
                    what = f"parameter {parameter.name} of {target.name}"
                    if parameter.name == "element":
                        self.report(
                            target.file,
                            target.line,
                            f"{what} takes the name `element` where a line opens "
                            f"{target.name}, which the generated code keeps for the "
                            "name of the open element",
                        )
                    typed = self.ts(
                        parameter.type, target.file, target.line, what, names
                    )
                    m.model(names)
                    held.append(f"readonly {parameter.name}: {typed}")
                choices.append(f"{{ {'; '.join(held)} }}")
            lines.append(
                "  const [opened, setOpened] = "
                f"useState<{' | '.join(choices)} | null>(null);"
            )
            functions.insert(0, ["  function close() {", "    setOpened(null);", "  }"])
        for function in functions:
            lines += ["", *function]
        if functions:
            lines.append("")
        lines.append("  return (")
        if m.opened:
            lines.append("    <>")
            lines += root.lines(3)
            lines += [f"      {line}" for line in shown]
            lines.append("    </>")
        else:
            lines += root.lines(2)
        lines += ["  );", "}"]
        kind = top.kind.name
        head = [self.header([top.file], f", {kind} {top.name}"), *m.imports.lines(), ""]
        for constant, text in m.constants.items():
            head.append(f"const {constant} = {text} as const;")
        if m.constants:
            head.append("")
        return "\n".join([*head, *lines]) + "\n"

    def opened_later(self, top: Element) -> bool:
        """Whether a line of any declared element opens this one."""
        return any(
            isinstance(value, Ran) and value.target is top
            for element in self.ui.elements
            for value in self.values(element)
        )

    def opened(self, m: Module, target: Element) -> str:
        """The line that writes an element while it is open."""
        name = pascal(target.name or "")
        m.use(GENERATED, f"./{kebab(name)}", name)
        given = [f"{p.name}={{opened.{p.name}}}" for p in target.parameters]
        placed = " ".join([name, *given, *self.passed(m, target), "onClose={close}"])
        return f"{{opened?.element === {js(target.name or '')} ? <{placed} /> : null}}"

    def passed(self, m: Module, other: Element) -> list[str]:
        """What a declared element takes from the one that writes it: the parameters
        of its page, and what it reads."""
        page = ["page={page}"] if self.stands(other) is not None else []
        m.paged = m.paged or bool(page)
        return [*page, *(f"{r.name}={{{r.name}}}" for r in self.reads(other))]

    def loaded(self, m: Module, read: Read) -> str:
        """The type of a read as a component takes it."""
        m.use(GENERATED, "./connection", "Loaded", True)
        names: set[str] = set()
        typed = self.held(read, names)
        m.model(names)
        return f"Loaded<{typed}>"

    def held(self, read: Read, names: set[str]) -> str:
        """The type of what a read gives. names takes each type of a record that it
        reads."""
        match read.value:
            case StateValue(record=record):
                name = record.name if record else "never"
                names.add(name)
                return f"readonly {name}[]"
            case HostValue(host=host):
                what = f"the value {host.name} of the host"
                return self.ts(host.type, host.description.file, host.line, what, names)

    def ts(
        self,
        t: Type,
        file: str,
        line: int,
        what: str,
        names: set[str],
        enums: bool = False,
    ) -> str:
        """A type of the model as the generated code writes it. names takes each type
        of a record that it reads. enums says that the type is that of a field of a
        record, which may be an enum whose values carry no fields: the type is then
        one of the enum's values, each as a text. A type that the generator does not
        map is a problem."""
        # Lists may nest through as many aliases as the check reads, and the
        # generator reads them from inside calls of its own, so a loop reads them:
        # the type of the items first, and then each list around it.
        lists: list[Type] = []
        while t.kind in ("list", "set") and t.item is not None:
            lists.append(t)
            t = t.item
        if t.kind == "text" and t.length is None:
            made = "string"
        elif t.kind == "int":
            made = "number"
        elif t.kind in ("entity", "struct") and t.record is not None:
            self.record(t.record, file, line)
            names.add(t.name)
            made = t.name
        elif t.kind == "enum" and t.values and enums and not t.carrying:
            made = " | ".join(js(value) for value in t.values)
        else:
            self.report(
                file,
                line,
                f"{what} is of type {_typed(t)}; the generator maps a text without a "
                "bound, an int, an entity, a struct, and a list or a set of these"
                + (", and an enum whose values carry no fields" if enums else ""),
            )
            made = "never"
        made = f"{made} | null" if t.optional else made
        for around in reversed(lists):
            wrapped = " | " in made or made.startswith("readonly ")
            made = f"readonly ({made})[]" if wrapped else f"readonly {made}[]"
            made = f"{made} | null" if around.optional else made
        return made

    # An element

    def part(self, element: Element) -> Part:
        """The part of an element: its kind, and each slot marked `variant` that it
        sets to `true`, in the description's order."""
        kind = element.kind
        chosen = [
            slot.name
            for slot in kind.slots
            if slot.variant and element.slots.get(slot.name) == (_TRUE,)
        ]
        name = pascal(kind.name) + "".join(pascal(slot) for slot in chosen)
        origin = f"the kind {kind.name}"
        if chosen:
            origin += f" with {listing(chosen)}"
        exposed = next(
            (
                x.name
                for x in kind.exposes
                if x.type.name == "item" and self.collection(kind, x.type.of)
            ),
            None,
        )
        record = pascal(exposed) if exposed else "Record"
        found = self.named(name, origin, record, element)
        found.users.add(element.id)
        return found

    def named(self, name: str, origin: str, record: str, element: Element) -> Part:
        found = self.parts.setdefault(name, Part(name, origin, record))
        if found.origin != origin:
            self.report(
                element.file,
                element.line,
                f"{origin} and {found.origin} both take the part {name}",
            )
        return found

    def collection(self, kind: Kind, name: str | None) -> bool:
        return any(s.name == name and s.type.name == "collection" for s in kind.slots)

    def prop(
        self,
        element: Element,
        part: Part,
        name: str,
        type: str,
        optional: bool,
        order: tuple[int, int],
        line: int | None = None,
    ) -> None:
        """Note that an element gives its part a prop. One part takes one type for
        each prop, and takes each prop from one slot."""
        line = element.line if line is None else line
        index, what = order
        slots = element.kind.slots
        source = (slots[index].name if index < len(slots) else "", what)
        found = part.props.setdefault(
            name, Prop(type, optional, order, element.file, line, source)
        )
        # One element that gives a prop twice is reported where it gives it.
        twice = element.id in found.users
        found.users.add(element.id)
        if found.source != source and not twice:
            self.report(
                element.file,
                line,
                f"the part {part.name} takes the prop `{name}` from two slots: from "
                f"one here, and from another on line {found.line} of "
                f"{self.ui.path(found.file)}",
            )
            return
        if found.type != type:
            self.report(
                element.file,
                line,
                f"the part {part.name} takes {name} as `{type}` here, and as "
                f"`{found.type}` on line {found.line} of {self.ui.path(found.file)}; "
                "one part takes one type for each prop",
            )

    def element(self, m: Module, element: Element, scope: Scope) -> Jsx:
        """The markup of one element, with the parts of its slots. scope holds the
        names that its lines read."""
        kind = element.kind
        served = self.served(kind)
        if not served:
            home = kind.root.description.name
            self.report(
                element.file,
                element.line,
                f"{kind.name} is a kind of {home}; the generator maps the kinds of "
                f"{DESCRIPTION}, which {DESCRIPTION_FILE} gives, their "
                f"specializations, and the kinds of a description that refines "
                f"{DESCRIPTION}",
            )
            # An element of another description is one place, whatever its lines
            # hold. Each element that its lines write is a place of its own.
            for values in element.slots.values():
                for value in values:
                    if isinstance(value, Child):
                        self.element(m, value.element, scope)
            return Jsx(pascal(kind.name))
        if element.when:
            self.report(
                element.file, element.line, "the generator does not map a `when` yet"
            )
        if element.lets:
            self.report(
                element.file, element.line, "the generator does not map a `let` yet"
            )
        part = self.part(element)
        m.use(APPLICATION, f"{self.s.parts}/{kebab(part.name)}", part.name)
        made = Jsx(part.name)
        if element.called is not None:
            # The name before the colon, as `people` of `tab people "People"`.
            code = _attribute("name", element.called)
            self.give(made, "name", code, element.file, element.line)
            self.prop(element, part, "name", "string", False, (-1, 0))
        # The draft that the kind exposes to the element's lines, and the items that
        # it exposes to the lines of a slot.
        patch = self.patch(element)
        if patch is not None:
            exposed, declared = patch
            scope = {**scope, exposed: Bound(exposed, patch=declared)}
        items = self.items(element)
        # An item that the kind exposes is the element's own in its lines, also
        # where the element gives no records from which to read the item. The slot
        # that gives the item, and a slot marked `subject`, are read before the
        # element has an item: their lines read the names around the element.
        own = {x.name for x in kind.exposes if x.type.name == "item"}
        inner = {name: bound for name, bound in scope.items() if name not in own}
        before = {x.type.of for x in kind.exposes if x.type.name == "item"}
        before |= {held.name for held in kind.slots if held.subject}
        outer = scope
        for index, slot in enumerate(kind.slots):
            if slot.name not in element.slots:
                continue
            line = element.lines[slot.name]
            if slot.name in element.conditional:
                at = element.conditioned.get(slot.name, line)
                self.report(element.file, at, "the generator does not map a `when` yet")
            if (self.page(element) and slot.name == PATH) or slot.variant:
                continue
            scope = outer if slot.name in before else inner
            if slot.reference:
                self.reference(m, element, part, index, slot, made, scope)
            elif slot.type.elements:
                self.nested(m, element, part, slot, made, scope, items)
            else:
                self.slot(m, element, part, index, slot, made, scope)
        return made

    def patch(self, element: Element) -> tuple[str, Input] | None:
        """The name under which an element's kind exposes a draft, with the input
        that the draft is of, for an element that takes one input."""
        kind = element.kind
        exposed = next(
            (
                x
                for x in kind.exposes
                if x.subject and x.type.partial and x.type.name == "input"
            ),
            None,
        )
        inputs = [
            value.input
            for held in kind.slots
            if _base(held.type) == "input"
            for value in element.slots.get(held.name, ())
            if isinstance(value, InputValue)
        ]
        if exposed is None or len(inputs) != 1:
            return None
        return exposed.name, inputs[0]

    def items(self, element: Element) -> Scope:
        """The items that an element's kind exposes: one of each slot that holds the
        records of a state or a list that the host gives."""
        found: Scope = {}
        for exposed in element.kind.exposes:
            if exposed.type.name != "item" or exposed.type.of is None:
                continue
            match element.slots.get(exposed.type.of, ()):
                case (StateValue(record=Record() as record),):
                    kind = "entity" if record.entity else "struct"
                    typed = Type(kind, name=record.name, record=record)
                    found[exposed.name] = Bound(exposed.name, typed, True)
                case (HostValue(host=host),) if host.type.item is not None:
                    found[exposed.name] = Bound(exposed.name, host.type.item, True)
        return found

    def mentions(self, value: Value, name: str) -> bool:
        """Whether a value, or a line of an element that it holds, reads a name."""
        match value:
            case NameValue(names=names):
                return names[0] == name
            case InsertedText(values=values):
                return any(self.mentions(held, name) for held in values)
            case Sent(arguments=arguments) | Placed(arguments=arguments):
                return any(self.mentions(held, name) for _, held in arguments)
            case Ran(value=held, arguments=arguments):
                return (held is not None and self.mentions(held, name)) or any(
                    self.mentions(given, name) for _, given in arguments
                )
            case Child(element=child):
                # An element whose kind exposes the name reads its own.
                if any(x.name == name for x in child.kind.exposes):
                    return False
                return any(self.mentions(held, name) for held in self.values(child))
        return False

    def nested(
        self,
        m: Module,
        element: Element,
        part: Part,
        slot: Slot,
        made: Jsx,
        scope: Scope,
        items: Scope,
    ) -> None:
        """The elements of a slot: the part's children, or a slot part with them. A
        slot part whose lines read an item that the kind exposes takes a function of
        the item."""
        line = element.lines[slot.name]
        values = element.slots[slot.name]
        reading = [
            name
            for name in items
            if not slot.main and any(self.mentions(value, name) for value in values)
        ]
        if len(reading) > 1:
            self.report(
                element.file,
                line,
                f"slot {slot.name} of {element.kind.name} reads {listing(reading)}; "
                "the generator maps a slot that reads one item",
            )
        item = reading[0] if reading else ""
        if item:
            m.claim(item, f"the item {item}", line)
            scope = {**scope, item: items[item]}
        if slot.main:
            # The elements of the main slot are the part's children, and no markup
            # binds an item for them. A line there names a field of the item's
            # record, as a column `row.name` does.
            for name, bound in items.items():
                typed = bound.type
                if (
                    typed is not None
                    and typed.record is not None
                    and not typed.optional
                ):
                    scope = {**scope, name: Bound(name, of=typed.record)}
        found: list[Jsx | Render | str] = []
        for value in values:
            match value:
                case Child(element=child):
                    found.append(self.element(m, child, scope))
                case Placed(element=other, arguments=arguments, when=when):
                    if when:
                        self.report(
                            element.file,
                            line,
                            "the generator does not map a `when` yet",
                        )
                    if arguments or other.parameters:
                        self.report(
                            element.file,
                            line,
                            "the generator does not map an argument of a declared "
                            "element that a line places yet",
                        )
                    if self.page(other):
                        self.report(
                            element.file,
                            line,
                            f"{other.name} is a page; the generator places no page "
                            "inside an element",
                        )
                    found.append(self.placed(m, other))
                case Unread(line=at):
                    self.report(element.file, at, self.other(slot, element.kind))
                case _:
                    self.report(element.file, line, self.other(slot, element.kind))
        if not found:
            return
        part.children.add(element.id)
        if not slot.type.optional:
            part.required.add(element.id)
        if slot.main:
            made.children.extend(found)
            return
        name = pascal(element.kind.name) + pascal(slot.name)
        origin = f"the slot {slot.name} of {element.kind.name}"
        inner = self.named(name, origin, pascal(item) if item else "Record", element)
        if inner.users and inner.item != item:
            self.report(
                element.file,
                line,
                f"the part {name} takes a function of an item where the lines of the "
                "slot read the item, and elements where they do not; one part takes "
                "its children one way",
            )
        inner.item = item
        inner.users.add(element.id)
        inner.children.add(element.id)
        inner.required.add(element.id)
        m.use(APPLICATION, f"{self.s.parts}/{kebab(name)}", name)
        if item:
            bound = items[item]
            names: set[str] = set()
            assert bound.type is not None
            typed = self.ts(bound.type, element.file, line, f"the item {item}", names)
            m.model(names)
            found = [
                Render(
                    f"{item}: {typed}", [f for f in found if not isinstance(f, Render)]
                )
            ]
        made.children.append(Jsx(name, [], found))

    def reference(
        self,
        m: Module,
        element: Element,
        part: Part,
        index: int,
        slot: Slot,
        made: Jsx,
        scope: Scope,
    ) -> None:
        """A slot marked `reference` that names a page: the part takes the page's
        path as a text."""
        name, line = camel(slot.name), element.lines[slot.name]
        match element.slots[slot.name]:
            case (Placed(element=other, arguments=arguments, when=False),) if self.page(
                other
            ):
                path = self.to(m, other, arguments, scope, element.file, line)
                if path is not None:
                    self.give(made, name, f"{name}={{{path}}}", element.file, line)
                    optional = slot.type.optional
                    self.prop(element, part, name, "string", optional, (index, 0), line)
            case _:
                self.report(
                    element.file,
                    line,
                    f"slot {slot.name} of {element.kind.name} is marked `reference`; "
                    "the generator maps there one page, and not under `when`",
                )

    def to(
        self,
        m: Module,
        page: Element,
        arguments: tuple[tuple[str, Value], ...],
        scope: Scope,
        file: str,
        line: int,
    ) -> str | None:
        """The code that gives a page's path, from the arguments that a line gives
        the page."""
        given = []
        for parameter, value in arguments:
            match value:
                case NameValue():
                    found = self.name(m, value, scope, file, line)
                    code = found[0] if found is not None else None
                case InsertedText():
                    code = self.template(m, value, scope, file, line)
                case Text(value=text):
                    code = js(text)
                case _:
                    code = None
                    self.report(
                        file,
                        line,
                        f"parameter {parameter} of {page.name}: the generator maps a "
                        "name in scope or a text as its argument",
                    )
            if code is None:
                return None
            given.append(f"{parameter}: {code}")
        m.use(GENERATED, "./routes", "paths")
        taken = f"{{ {', '.join(given)} }}" if given else ""
        return f"paths.{page.name}({taken})"

    def placed(self, m: Module, other: Element) -> str:
        """The line that places a declared element, with what it reads."""
        name = pascal(other.name or "")
        m.use(GENERATED, f"./{kebab(name)}", name)
        return f"<{' '.join([name, *self.passed(m, other)])} />"

    def other(self, slot: Slot, kind: Kind) -> str:
        """The problem of a value that the generator does not map in a slot."""
        return (
            f"slot {slot.name} of {kind.name}: the generator maps "
            f"{_MAPPED.get(_base(slot.type), 'no value of this type')} there, and not "
            "a value of this form"
        )

    # A slot with a value

    def slot(
        self,
        m: Module,
        element: Element,
        part: Part,
        index: int,
        slot: Slot,
        made: Jsx,
        scope: Scope,
    ) -> None:
        kind, name = element.kind, camel(slot.name)
        values, line = element.slots[slot.name], element.lines[slot.name]
        t = slot.type
        optional = t.optional
        what = f"slot {slot.name} of {kind.name}"
        if t.name == "bool":
            # A bool without the mark `variant` is a prop of the part.
            if len(values) == 1 and isinstance(values[0], Flag):
                code = name if values[0].value else f"{name}={{false}}"
                self.give(made, name, code, element.file, line)
                self.prop(element, part, name, "boolean", True, (index, 0), line)
            else:
                self.report(element.file, line, self.other(slot, kind))
            return
        if t.name == "event":
            sent = values[0] if len(values) == 1 else None
            if isinstance(sent, Sent):
                self.sends(m, element, part, index, slot, sent, made, scope)
            else:
                for value in values or [None]:
                    at = value.line if isinstance(value, Unread) else line
                    self.report(element.file, at, self.other(slot, kind))
            # A reaction is a place of its own, whatever the event's line holds.
            event = sent.event if isinstance(sent, Sent) else None
            self.reactions(m, element, part, index, event, made, scope)
            return
        listed = t.name == "list" and t.item is not None
        if _base(t) not in (_EMPTY_ITEM if listed else _MAPPED):
            self.report(
                element.file,
                line,
                f"{what} is of type {_shown(t)}, which the generator does not map yet",
            )
            return
        if t.name == "list" and t.item is not None:
            given = [self.item(m, element, slot, t.item, v, scope) for v in values]
            if any(item is None for item in given):
                return
            items = [item for item in given if item is not None]
            types = {item[1] for item in items}
            if len(types) > 1:
                self.report(
                    element.file,
                    line,
                    f"{what} holds values of several forms; the generator maps a "
                    "list of values of one form",
                )
                return
            listed = f"[{', '.join(item[0] for item in items)}]"
            # A list that reads a name in scope stands in the markup.
            if all(item[2] for item in items):
                listed = m.constant(name, listed, what, line)
            self.give(made, name, f"{name}={{{listed}}}", element.file, line)
            item = types.pop() if types else _EMPTY_ITEM[t.item.name]
            typed = f"readonly {item.replace('RECORD', part.record)}[]"
            part.generic = part.generic or "RECORD" in item
            self.prop(element, part, name, typed, optional, (index, 0), line)
            return
        if len(values) != 1:
            self.report(element.file, line, self.other(slot, kind))
            return
        value = values[0]
        match t.name, value:
            case "collection", StateValue(record=Record() as record):
                state = value.state.name
                self.give(made, name, f"{name}={{{state}}}", element.file, line)
                part.generic = True
                typed = f"Loaded<readonly {part.record}[]>"
                self.prop(element, part, name, typed, optional, (index, 0), line)
                exposed = next(
                    (
                        x
                        for x in kind.exposes
                        if x.type.name == "item" and x.type.of == slot.name
                    ),
                    None,
                )
                if exposed is not None:
                    key = self.key(m, element, record, line)
                    keyed = f"{camel(exposed.name)}Key"
                    self.give(made, keyed, f"{keyed}={{{key}}}", element.file, line)
                    typed = f"({camel(exposed.name)}: {part.record}) => string"
                    self.prop(
                        element,
                        part,
                        f"{camel(exposed.name)}Key",
                        typed,
                        optional,
                        (index, 1),
                        line,
                    )
            case "collection", HostValue(host=host):
                self.give(made, name, f"{name}={{{host.name}}}", element.file, line)
                names: set[str] = set()
                typed = f"Loaded<{self.held(Read(host.name, value), names)}>"
                kept = host.type.item
                if kept is not None and kept.record is not None and not kept.optional:
                    # Records, as those of a state: the part's type parameter.
                    part.generic = True
                    missing = " | null" if host.type.optional else ""
                    typed = f"Loaded<readonly {part.record}[]{missing}>"
                elif names:
                    self.report(
                        element.file,
                        line,
                        f"{what} reads the value {host.name} of the host, of type "
                        f"{_typed(host.type)}; the generator maps there a list or a "
                        "set of records, of texts, or of whole numbers",
                    )
                self.prop(element, part, name, typed, optional, (index, 0), line)
            case "action", Ran() | Unread():
                call = self.act(m, element, value, element.file, line, False, scope)
                if call is not None:
                    code = f"{name}={{() => {call}}}"
                    self.give(made, name, code, element.file, line)
                    self.prop(
                        element, part, name, "() => void", optional, (index, 0), line
                    )
            case _:
                item = self.item(m, element, slot, t, value, scope)
                if item is None:
                    return
                text, typed, _ = item
                if isinstance(value, Text):
                    code = _attribute(name, value.value)
                elif isinstance(value, LabelValue):
                    code = f"{name}={{{m.constant(name, text, what, line)}}}"
                else:
                    code = f"{name}={{{text}}}"
                self.give(made, name, code, element.file, line)
                part.generic = part.generic or "RECORD" in typed
                typed = typed.replace("RECORD", part.record)
                self.prop(element, part, name, typed, optional, (index, 0), line)

    def item(
        self,
        m: Module,
        element: Element,
        slot: Slot,
        t: SlotType,
        value: Value,
        scope: Scope,
    ) -> tuple[str, str, bool] | None:
        """One value of a slot as the code writes it, the type of its prop, where
        RECORD stands for the part's type parameter, and whether the value is the
        same wherever it stands, so that it may be a constant of the module. A value
        of a form that the generator does not map is a problem."""
        file, line = element.file, element.lines[slot.name]
        match t.name, value:
            case "text" | "value", Text(value=text):
                return js(text), "string", True
            case "text" | "value", InsertedText():
                code = self.template(m, value, scope, file, line)
                return (code, "string", False) if code is not None else None
            case "value" | "data_ref", FieldValue(field=by, record=record):
                typed = "Field" if t.name == "value" else "Field<keyof RECORD & string>"
                return self.descriptor(m, record, by, file, line), typed, True
            case "value", NameValue(names=(head, by)) if (
                head in scope and scope[head].patch is not None
            ):
                # A field of the draft, as `field draft.value`.
                declared = scope[head].patch
                assert declared is not None
                held = next((f for f in declared.fields if f.name == by), None)
                if held is None or declared.record is None:
                    self.report(file, line, self.other(slot, element.kind))
                    return None
                return (
                    self.descriptor(m, declared.record, held, file, line),
                    "Field",
                    True,
                )
            case "value", NameValue(names=(head, by)) if (
                head in scope and scope[head].of is not None
            ):
                # A field of the item where no markup binds it, as a column
                # `row.value`: the field that the bare name gives.
                record = scope[head].of
                assert record is not None
                held = next((f for f in record.fields if f.name == by), None)
                if held is None:
                    self.report(file, line, self.other(slot, element.kind))
                    return None
                return self.descriptor(m, record, held, file, line), "Field", True
            case "text" | "value", NameValue():
                found = self.name(m, value, scope, file, line)
                if found is None:
                    return None
                code, typed = found
                if (
                    typed.kind in ("entity", "struct")
                    and t.name == "value"
                    and not typed.optional
                ):
                    return code, "Partial<RECORD>", False
                if _plain(typed):
                    return code, "string", False
                if typed.optional:
                    self.report(
                        file,
                        line,
                        f"slot {slot.name} of {element.kind.name}: the generator maps "
                        f"there a value that is never missing, and {'.'.join(value.names)} "
                        f"is of type {_typed(typed)}",
                    )
                    return None
                self.report(file, line, self.other(slot, element.kind))
            case "label", LabelValue():
                return _label(value), "Label", True
            case "order", SortKey(field=FieldValue(field=by, record=record)):
                descriptor = self.descriptor(m, record, by, file, line)
                descending = "true" if value.descending else "false"
                return (
                    f"{{ by: {descriptor}, descending: {descending} }}",
                    "SortKey<RECORD>",
                    True,
                )
            case "input", InputValue(input=declared):
                found = self.input(m, declared, file, line)
                return (found, "Input<RECORD>", True) if found is not None else None
            case _, Unread(line=at):
                self.report(file, at, self.other(slot, element.kind))
            case _:
                self.report(file, line, self.other(slot, element.kind))
        return None

    # The names that a line reads

    def name(
        self, m: Module, value: NameValue, scope: Scope, file: str, line: int
    ) -> tuple[str, Type] | None:
        """The code that reads a name in scope, or a field of its value, with the
        type of what it reads. A name that the generator cannot read is a problem."""
        bound = scope.get(value.names[0])
        code, typed = (bound.code, bound.type) if bound is not None else ("", None)
        m.paged = m.paged or code.startswith("page.")
        for part in value.names[1:]:
            if typed is not None and typed.optional:
                self.report(
                    file,
                    line,
                    f"{'.'.join(value.names)}: the generator reads a field of a value "
                    "that is never missing, and this one is of type "
                    f"{_typed(typed)}",
                )
                return None
            record = typed.record if typed is not None else None
            held = (
                next((f for f in record.fields if f.name == part), None)
                if record
                else None
            )
            if record is None or held is None:
                typed = None
                break
            self.record(record, file, line)
            code, typed = f"{code}.{part}", self.ui.type(held)
        if typed is None:
            self.report(
                file,
                line,
                f"{'.'.join(value.names)}: the generator reads a parameter of the "
                "declared element or of its page, the item that a kind exposes to "
                "the lines of a slot, and a field of one of these",
            )
            return None
        if typed.record is not None:
            self.record(typed.record, file, line)
        return code, typed

    def template(
        self, m: Module, text: InsertedText, scope: Scope, file: str, line: int
    ) -> str | None:
        """A text with insertions as a template of the generated code. An insertion
        is a name that reads a text, a whole number, a record of an entity, or a
        list or a set of these."""
        made = _piece(text.pieces[0])
        for value, piece in zip(text.values, text.pieces[1:], strict=True):
            found = (
                self.name(m, value, scope, file, line)
                if isinstance(value, NameValue)
                else None
            )
            written = None if found is None else self.inserted(m, *found, file, line)
            if written is None:
                self.report(
                    file,
                    line,
                    "the generator maps an insertion that names, in scope, a text, a "
                    "whole number, a record of an entity that one field keys, or a "
                    "list or a set of these",
                )
                return None
            made += f"${{{written}}}{_piece(piece)}"
        return f"`{made}`"

    def inserted(
        self, m: Module, code: str, typed: Type, file: str, line: int
    ) -> str | None:
        """The code that writes a value in a text: a text and a whole number as they
        are, a record of an entity as its identity, and a list or a set as its items
        with a comma and a space between them."""
        listed = typed.kind in ("list", "set") and typed.item is not None
        one = typed.item if listed and typed.item is not None else typed
        if typed.optional or one.optional:
            return None
        if one.kind in ("text", "int"):
            return f'{code}.join(", ")' if listed else code
        record = one.record
        if one.kind != "entity" or record is None or len(record.key) != 1:
            return None
        self.record(record, file, line)
        self.keyed.add(record.name)
        key = f"{record.name}_key"
        m.use(GENERATED, "./model", key)
        return f'{code}.map({key}).join(", ")' if listed else f"{key}({code})"

    def locals(self, value: Value, scope: Scope) -> list[str]:
        """The names that the markup binds and a value reads, as `row`."""
        match value:
            case NameValue(names=names):
                bound = scope.get(names[0])
                return [names[0]] if bound is not None and bound.local else []
            case InsertedText(values=values):
                return [name for held in values for name in self.locals(held, scope)]
        return []

    # The model that the elements read

    def record(self, record: Record, file: str, line: int) -> None:
        """Note a record that the generated model declares, with the type of each of
        its fields."""
        first = self.records.setdefault(record.name, record)
        if first is not record and first != record:
            self.report(
                file,
                line,
                f"two entities or structs of the name {record.name} take one type in "
                "the generated model",
            )
        if first is not record or (record.name, "") in self.fields:
            return
        self.fields[record.name, ""] = ""
        # A field's type may be a record whose field is another record, and so on
        # through any number of structs, so the records wait on a stack, each with
        # the fields that it has yet to type: the call that notes the first of them
        # types the fields, and a call that a field's type makes only puts its
        # record on top. The record on top goes first, so the records are noted in
        # the order of calls inside one another, which decides the first of two
        # records of one name.
        self.waiting.append((record, iter(record.fields)))
        if len(self.waiting) > 1:
            return
        while self.waiting:
            typing, rest = self.waiting[-1]
            held = next(rest, None)
            if held is None:
                self.waiting.pop()
                continue
            what = f"field {held.name} of {typing.name}"
            typed = self.ts(
                self.ui.type(held), held.file, held.line, what, set(), enums=True
            )
            self.fields[typing.name, held.name] = typed

    def descriptor(
        self, m: Module, record: Record, by: Field, file: str, line: int
    ) -> str:
        """The name of a field's descriptor in the generated model. A field that an
        element shows or fills is a text or a whole number."""
        self.record(record, file, line)
        typed = self.ui.type(by)
        if typed.kind in ("entity", "struct", "list", "set", "enum"):
            self.report(
                by.file,
                by.line,
                f"field {by.name} of {record.name} is of type {_typed(typed)}; the "
                "generator maps a field of type text or int in an element",
            )
        self.described.setdefault(record.name, set()).add(by.name)
        name = f"{record.name}_{by.name}"
        m.use(GENERATED, "./model", name)
        return name

    def key(self, m: Module, element: Element, record: Record, line: int) -> str:
        """The name of the function that gives a record's key as a text."""
        self.record(record, element.file, line)
        if len(record.key) != 1:
            self.report(
                element.file,
                line,
                f"{record.name} has {len(record.key)} identity fields; the generator "
                "maps the records of an entity that one field keys",
            )
        self.keyed.add(record.name)
        name = f"{record.name}_key"
        m.use(GENERATED, "./model", name)
        return name

    def input(self, m: Module, declared: Input, file: str, line: int) -> str | None:
        """The name of an input in the generated model."""
        if declared.record is None or declared.partial:
            self.report(
                file,
                line,
                f"the generator maps an input that takes fields of one entity or "
                f"struct and is no patch, and {declared.name} is not one",
            )
            return None
        first = self.inputs.setdefault(declared.name, declared)
        if first != declared:
            self.report(
                file,
                line,
                f"two inputs of the name {declared.name} take one type in the "
                "generated model",
            )
        self.record(declared.record, file, line)
        for held in declared.fields:
            typed = self.ui.type(held)
            if _item(typed).kind == "enum":
                # The generated model types a field of an enum, and of a list or a
                # set of an enum's values, and no part fills one.
                self.report(
                    held.file,
                    held.line,
                    f"field {held.name} of {declared.record.name} is of type "
                    f"{_typed(typed)}; the generator maps no field of an enum in an "
                    "input yet",
                )
            self.described.setdefault(declared.record.name, set()).add(held.name)
        m.use(GENERATED, "./model", declared.name)
        return declared.name

    def state(self, read: Read) -> None:
        """Note a read of the generated connection: a state, with the type of its
        records, or a value of the host."""
        name = read.name
        match read.value:
            case StateValue(state=state, record=record):
                file, line = state.file, state.line
                if record is not None:
                    self.record(record, file, line)
                    if record.name in CONNECTION_NAMES:
                        self.report(
                            record.file,
                            record.line,
                            f"the type of {record.name} takes the name "
                            f"`{record.name}`, which the generated connection keeps "
                            "for another type",
                        )
            case HostValue(host=host):
                file, line = host.description.file, host.line
        if name in REACT_PROPS:
            self.report(
                file,
                line,
                f"{_read(read)} would be the prop `{name}` of a generated "
                "component, which React keeps for itself",
            )
        first = self.states.setdefault(name, read)
        if first != read:
            self.report(
                file,
                line,
                f"two states or values of the host of the name {name} take one read "
                "in the generated connection",
            )

    # Actions and events

    def act(
        self,
        m: Module,
        element: Element,
        action: Value,
        file: str,
        line: int,
        refused: bool,
        scope: Scope,
    ) -> str | None:
        """The code that runs one action. refused says that it stands in a reaction
        to a refusal, where `refusal.message` is in scope."""
        if not isinstance(action, Ran):
            at = action.line if isinstance(action, Unread) else line
            self.report(
                file,
                at,
                "the generator maps an action with one value: `absent`, a label, a "
                "text in scope, a text with insertions, or `refusal.message`; and "
                "`open` with a declared element",
            )
            return None
        if self.opens(action.action):
            target = action.target
            if target is None:
                self.report(
                    file, line, "the generator maps `open` with a declared element"
                )
                return None
            if self.page(target):
                path = self.to(m, target, action.arguments, scope, file, line)
                if path is None:
                    return None
                if not m.navigates:
                    m.navigates = True
                    m.use(PACKAGE, "react-router", "useNavigate")
                    m.claim("navigate", "the opening of a page", line)
                return f"navigate({path})"
            given = []
            for parameter, value in action.arguments:
                found = (
                    self.name(m, value, scope, file, line)
                    if isinstance(value, NameValue)
                    else None
                )
                if found is None:
                    self.report(
                        file,
                        line,
                        f"parameter {parameter} of {target.name}: the generator maps "
                        "a name in scope as its argument",
                    )
                    continue
                given.append(f"{parameter}: {found[0]}")
            return m.open(target, given, line)
        declared = action.action
        name = camel(declared.name)
        first = self.actions.setdefault(name, declared)
        if first != declared:
            self.report(
                file,
                line,
                f"the actions {declared.name} and {first.name} both take the name "
                f"`{name}` in the generated code",
            )
        home = declared.description.file
        if pascal(declared.name) == "Label":
            self.report(
                home,
                declared.line,
                f"action {declared.name} takes the name `Label` in the generated "
                "types of the actions, which they keep for the type of a label",
            )
        for parameter in declared.parameters:
            if _kept(camel(parameter.name)):
                self.report(
                    home,
                    declared.line,
                    f"parameter {parameter.name} of action {declared.name} takes the "
                    f"name `{camel(parameter.name)}` in the generated code, which "
                    "the language keeps for itself",
                )
        typed = self.action_type(declared)
        if typed is None or action.target is not None:
            self.report(
                file,
                line,
                f"action {declared.name}: the generator maps an action of the "
                "application with no parameter, or with one of type text or label",
            )
            return None
        m.use(APPLICATION, f"{self.s.actions}/{kebab(declared.name)}", name)
        match action.value:
            case None:
                return f"{name}()"
            case Absent():
                return f"{name}(null)"
            case LabelValue():
                return f"{name}({_label(action.value)})"
            case NameValue() if (
                refused and action.value == _MESSAGE and "refusal" not in scope
            ):
                m.claim("refusal", "the refusal of a reaction", line)
                return f"{name}(refusal.message)"
            case InsertedText():
                text = self.template(m, action.value, scope, file, line)
                if text is None:
                    return None
                if "Label" in typed:
                    return f"{name}({{ id: null, text: {text} }})"
                return f"{name}({text})"
            case NameValue() if action.value.names[0] in scope:
                found = self.name(m, action.value, scope, file, line)
                if found is None:
                    return None
                if found[1].kind == "text" and "string" in typed:
                    return f"{name}({found[0]})"
        at = action.value.line if isinstance(action.value, Unread) else line
        self.report(
            file,
            at,
            f"action {declared.name}: the generator maps `absent`, a label, a text "
            "in scope, a text with insertions, or `refusal.message` as its value",
        )
        return None

    def action_type(self, action: Action) -> str | None:
        """The parameters of an action of the application, as its type writes them."""
        found = []
        for parameter in action.parameters:
            t = parameter.type
            if t.kind == "label" and not t.optional:
                found.append(f"{camel(parameter.name)}: Label")
            elif t.kind == "text" and t.length is None:
                typed = "string | null" if t.optional else "string"
                found.append(f"{camel(parameter.name)}: {typed}")
            else:
                return None
        return ", ".join(found) if len(found) < 2 else None

    def sends(
        self,
        m: Module,
        element: Element,
        part: Part,
        index: int,
        slot: Slot,
        sent: Sent,
        made: Jsx,
        scope: Scope,
    ) -> None:
        """The function that sends an element's event. It takes what the part
        exposes, where the kind exposes a draft, then each name that the markup binds
        and the arguments read, as the row of a table, and then what the part holds
        for the event, which it sends beside the event and never reads."""
        kind, name, line = element.kind, camel(slot.name), element.lines[slot.name]
        event = sent.event
        patch = self.patch(element)
        drafted = any(
            x.subject and x.type.partial and x.type.name == "input"
            for x in kind.exposes
        )
        if drafted and patch is None:
            self.report(
                element.file,
                line,
                f"the generator maps an event of a {kind.name} that takes one input, "
                "whose draft the kind exposes",
            )
            return
        self.event(event, element.file, line)
        given = dict(sent.arguments)
        arguments, missing, bound = [], [], []
        drafts = False
        for parameter in event.parameters:
            value = given.get(parameter.name)
            code = None
            match value:
                case NameValue(names=(head, by)) if (
                    patch is not None
                    and head == patch[0]
                    and any(f.name == by for f in patch[1].fields)
                ):
                    drafts = True
                    code = f"{head}.{by}"
                    if parameter.type.optional:
                        # A field that the part leaves out of the draft is absent.
                        code += " ?? null"
                    else:
                        missing.append(f"{head}.{by} === undefined")
                case NameValue():
                    found = self.name(m, value, scope, element.file, line)
                    code = found[0] if found is not None else ""
                case InsertedText():
                    code = self.template(m, value, scope, element.file, line) or ""
                case Text(value=text):
                    code = js(text)
            if code is None:
                self.report(
                    element.file,
                    line,
                    f"parameter {parameter.name} of {event.name}: the generator maps "
                    "as its argument a field of the draft, a name in scope, or a text",
                )
                continue
            if value is not None:
                bound += [n for n in self.locals(value, scope) if n not in bound]
            arguments.append(f"{parameter.name}: {code}")
        if patch is not None and bound:
            self.report(
                element.file,
                line,
                f"the generator does not map an event that reads a draft and "
                f"{listing(bound)}",
            )
            return
        declared = None
        if patch is not None:
            declared = self.input(m, patch[1], element.file, line)
            if declared is None:
                return
        m.sends = True
        m.use(APPLICATION, self.s.connection, "send")
        where = f"the {kind.name} on line {element.line}"
        function = m.unique(name, f"the function that sends the event of {where}", line)
        m.claim("outcome", "the outcome of an event", line)
        m.claim("held", "what a part holds for its event", line)
        taken = []
        if patch is not None and declared is not None:
            m.claim(patch[0], f"the name {patch[0]} of {kind.name}", line)
            typed = f"{{ readonly {patch[0]}: Partial<{declared}> }}"
            # A function that reads no field of the draft takes it unread.
            taken.append(
                f"{{ {patch[0]} }}: {typed}" if drafts else "_exposed: unknown"
            )
        for local in bound:
            names: set[str] = set()
            held = scope[local].type
            assert held is not None
            what = f"the item {local}"
            taken.append(f"{local}: {self.ts(held, element.file, line, what, names)}")
            m.model(names)
        taken.append("held?: unknown")
        lines = [f"  async function {function}({', '.join(taken)}) {{"]
        if missing:
            lines += [
                f"    if ({' || '.join(missing)}) {{",
                "      return null;",
                "    }",
            ]
        sending = f"{{ {', '.join(arguments)} }}" if arguments else "{}"
        beside = "{ page, held }" if m.page is not None else "{ held }"
        m.paged = m.paged or m.page is not None
        lines += [
            f"    const outcome = await send({js(event.name)}, {sending}, {beside});",
            "    if (outcome.admitted) {",
            "      await revalidator.revalidate();",
            "    }",
            "    return outcome;",
            "  }",
        ]
        m.functions.append(lines)
        code = (
            f"{name}={{(held) => {function}({', '.join(bound)}, held)}}"
            if bound
            else f"{name}={{{function}}}"
        )
        self.give(made, name, code, element.file, line)
        part.generic = part.event = True
        exposed = (
            f"exposed: {{ readonly {patch[0]}: Partial<{part.record}> }}, "
            if patch is not None
            else ""
        )
        typed = f"({exposed}held?: unknown) => Promise<Outcome<Event> | null>"
        self.prop(element, part, name, typed, slot.type.optional, (index, 0), line)

    def reactions(
        self,
        m: Module,
        element: Element,
        part: Part,
        index: int,
        event: Event | None,
        made: Jsx,
        scope: Scope,
    ) -> None:
        """The reactions of an element that sends an event: a handler of its part
        for each outcome. event is the event that the element sends, where the
        generator maps its line."""
        refusals = []
        for reaction in element.reactions:
            if reaction.outcome != "refused":
                self.handler(m, element, part, index, [reaction], None, made, scope)
            elif reaction.code is None and not reaction.default:
                self.report(
                    reaction.file,
                    reaction.line,
                    "the generator maps the `on refused` of a description, and an "
                    "element's own with a code, and not an element's own without a "
                    "code yet",
                )
            else:
                refusals.append(reaction)
        # The clauses of a refusal make one handler, which chooses by the code. A
        # clause with a code needs the event, whose codes give the names their types.
        coded = any(reaction.code is not None for reaction in refusals)
        if refusals and (event is not None or not coded):
            self.handler(m, element, part, index, refusals, event, made, scope)

    def handler(
        self,
        m: Module,
        element: Element,
        part: Part,
        index: int,
        clauses: list[Reaction],
        event: Event | None,
        made: Jsx,
        scope: Scope,
    ) -> None:
        """The handler of one outcome. clauses holds the one clause of a success,
        or each clause of a refusal: those with a code first, as the element writes
        them, and then the one without a code, which runs for every other code."""
        refused = clauses[0].outcome == "refused"
        codes = {} if event is None else {code.name: code for code in event.codes}
        branches: list[tuple[str | None, str]] = []
        reads = False
        for reaction in clauses:
            # In a reaction to a refusal, `refusal` is the refusal, also where a
            # name around the element is `refusal`. A name of the clause comes
            # first, as `vard check` reads it.
            inner = scope
            if refused:
                inner = {x: bound for x, bound in scope.items() if x != "refusal"}
            code = codes.get(reaction.code or "")
            if reaction.code is not None:
                if code is None or len(code.parameters) != len(reaction.names):
                    return
                if any(reaction.code == taken for taken, _ in branches):
                    # The first clause of a code runs, so a second one never does.
                    self.report(
                        reaction.file,
                        reaction.line,
                        f"the element has a second `on refused` for the code "
                        f"{reaction.code}; the generator maps one clause for each code",
                    )
                    return
                reads = True
                m.claim("refusal", "the refusal of a reaction", reaction.line)
                given = zip(reaction.names, code.parameters, strict=True)
                inner = {
                    **inner,
                    **{
                        name: Bound(f"refusal.arguments.{held.name}", held.type)
                        for name, held in given
                    },
                }
            calls = [
                self.act(m, element, x, reaction.file, reaction.line, refused, inner)
                for x in reaction.actions
            ]
            if any(call is None for call in calls):
                return
            found = [call for call in calls if call is not None]
            reads = reads or (
                refused
                and "refusal" not in inner
                and any(
                    isinstance(x, Ran) and x.value == _MESSAGE for x in reaction.actions
                )
            )
            if len(clauses) == 1 and reaction.code is None:
                body = found[0] if len(found) == 1 else _block(found)
                break
            if found or reaction.code is not None:
                branches.append((reaction.code, _block(found)))
        else:
            chain = " else ".join(
                block if code is None else f"if (refusal.code === {js(code)}) {block}"
                for code, block in branches
            )
            body = f"{{ {chain} }}"
        taken = "refusal" if reads else ""
        name = "onRefused" if refused else "onSuccess"
        first = clauses[0]
        self.give(made, name, f"{name}={{({taken}) => {body}}}", first.file, first.line)
        typed = (
            '(refusal: Events[Event]["refusal"]) => void'
            if refused
            else '(response: Events[Event]["response"]) => void'
        )
        order = (index, 2 if refused else 1)
        self.prop(element, part, name, typed, True, order, first.line)

    def event(self, event: Event, file: str, line: int) -> None:
        """Note an event that the generated code sends, with the types of its
        arguments, of its response, and of the arguments of each code that it can
        report."""
        first = self.events.setdefault(event.name, event)
        if first is not event:
            # Two events of one name, as one of each of two models, take one entry
            # where the generated code writes the same entry for both.
            if first != event and event not in self.agreeing:
                self.agree(first, event, file, line)
            return
        if event.name in self.signatures:
            return

        def typed(held: Iterable, what: str, at_file: str, at: int) -> str:
            made = "; ".join(
                f"readonly {p.name}: "
                + self.ts(p.type, at_file, at, what.format(p.name), self.sent)
                for p in held
            )
            return f"{{ {made} }}" if made else EMPTY

        self.signatures[event.name] = (
            typed(
                event.parameters,
                f"parameter {{}} of {event.name}",
                event.file,
                event.line,
            ),
            typed(
                event.returns,
                f"field {{}} of the response of {event.name}",
                event.file,
                event.line,
            ),
        )
        for code in event.codes:
            known = self.reported.setdefault(code.name, (code, event))
            if known[0] is not code:
                self.agree_code(known, (code, event), file, line)
            if code.name not in self.codes:
                self.codes[code.name] = typed(
                    code.parameters,
                    f"parameter {{}} of code {code.name}",
                    code.file or event.file,
                    code.line or event.line,
                )

    def agree(self, first: Event, event: Event, file: str, line: int) -> None:
        """Note a second event of a name that is in use, and report what it differs
        in from the first. The two take one entry in the generated events, so they
        must have the same parameters, the same response, and the same codes."""
        entry = f"two events of the name {event.name} take one entry in the generated events"
        places = [_place(first.file, first.line), _place(event.file, event.line)]
        differs = False
        for what, held in (
            ("parameters", (first.parameters, event.parameters)),
            ("responses", (first.returns, event.returns)),
        ):
            if _shapes(held[0]) != _shapes(held[1]):
                differs = True
                self.report(
                    file,
                    line,
                    f"{entry}, and their {what} differ: {_signature(held[0])} in "
                    f"{places[0]} and {_signature(held[1])} in {places[1]}",
                )
        names = [[code.name for code in each.codes] for each in (first, event)]
        if names[0] != names[1]:
            differs = True
            self.report(
                file,
                line,
                f"{entry}, and their codes differ: {listing(names[0]) or 'none'} in "
                f"{places[0]} and {listing(names[1]) or 'none'} in {places[1]}",
            )
        else:
            before = len(self.problems)
            for known, code in zip(first.codes, event.codes, strict=True):
                self.agree_code((known, first), (code, event), file, line)
            differs = differs or len(self.problems) != before
        if differs:
            return
        self.agreeing.append(event)
        self.records_of((*event.parameters, *event.returns), file, line)

    def records_of(self, held: tuple[Parameter, ...], file: str, line: int) -> None:
        """Note the records that the types of a second event or code name. They are
        records of its own file, and the generated model holds one type of each
        name, so two records of one name are reported."""
        for parameter in held:
            typed = parameter.type
            while typed.item is not None:
                typed = typed.item
            if typed.record is not None:
                self.record(typed.record, file, line)

    def agree_code(
        self,
        first: tuple[Code, Event],
        other: tuple[Code, Event],
        file: str,
        line: int,
    ) -> None:
        """Report what a second code of a name differs in from the first. The two
        take one entry in the generated codes and one message."""
        (known, by), (code, event) = first, other
        entry = (
            f"two codes of the name {code.name} take one entry in the generated events"
        )
        places = [
            _place(known.file or by.file, known.line or by.line),
            _place(code.file or event.file, code.line or event.line),
        ]
        if _shapes(known.parameters) != _shapes(code.parameters):
            self.report(
                file,
                line,
                f"{entry}, and their parameters differ: {_signature(known.parameters)} "
                f"in {places[0]} and {_signature(code.parameters)} in {places[1]}",
            )
        else:
            self.records_of(code.parameters, file, line)
        if known.label != code.label:
            labels = [
                "no label" if x.label is None else js(x.label) for x in (known, code)
            ]
            self.report(
                file,
                line,
                f"{entry}, and their labels differ: {labels[0]} in {places[0]} and "
                f"{labels[1]} in {places[1]}",
            )

    # The files that the generator writes beside the declared elements

    def routes(self, pages: list[Element], frame: Element | None) -> str:
        entries: list[str] = []
        taken: dict[str, tuple[Element, str]] = {}
        paths: dict[str, str] = {}
        rooted = False
        for page in pages:
            values = page.slots.get(PATH, ())
            line = page.lines.get(PATH, page.line)
            found = self.path(page, values[0], line) if len(values) == 1 else None
            if found is None:
                self.report(
                    page.file,
                    line,
                    f"slot {PATH} of {PAGE}: the generator maps there a text whose "
                    "insertions are the page's parameters, each a whole part of the "
                    "path, as `/orders/{id}`",
                )
                continue
            pieces, names = found
            path = pieces[0]
            # A path that a line opens starts at the root, whatever page the line is
            # on: the router reads a path without a first `/` from that page.
            start = "/" + pieces[0].lstrip("/")
            made = _piece(start)
            for name, piece in zip(names, pieces[1:], strict=True):
                path += f":{name}{piece}"
                made += f"${{part(page.{name})}}{_piece(piece)}"
            first, other = taken.setdefault(_routed(path), (page, path))
            if first is not page:
                self.report(
                    page.file,
                    line,
                    f"{page.name} and {first.name} have the paths {path} and {other}, "
                    "which React Router reads as one path: a first or a last `/` "
                    "makes no other path, and neither does the name of a parameter",
                )
            module = js(f"./{kebab(pascal(page.name or ''))}")
            # The router tells the case of letters apart, as Vard does.
            route = f"path: {js(path)}, caseSensitive: true"
            entries.append(f"{{ {route}, lazy: () => import({module}) }},")
            rooted = rooted or (not names and not start.strip("/"))
            paths[page.name or ""] = (
                f"(page: Pages[{js(page.name or '')}]) => `{made}`"
                if page.parameters
                else f"() => {js(start)}"
            )
        lines = ["export const routes = ["]
        home = self.home(frame) if frame is not None else None
        if frame is None:
            lines += [f"  {entry}" for entry in entries]
        else:
            # Every page stands inside the frame: its route has no path, and the pages'
            # routes are its children. The address `/` opens the home.
            if home is not None and not rooted:
                redirect = f"loader: () => redirect(paths.{home.name}())"
                entries.insert(0, f"{{ index: true, {redirect} }},")
            module = js(f"./{kebab(pascal(frame.name or ''))}")
            lines += [
                "  {",
                f"    lazy: () => import({module}),",
                "    children: [",
                *(f"      {entry}" for entry in entries),
                "    ],",
                "  },",
            ]
        imported = (
            'import { redirect, type RouteObject } from "react-router";'
            if home is not None and not rooted
            else 'import type { RouteObject } from "react-router";'
        )
        head = [self.header(self.written()), imported]
        if any(page.parameters for page in pages):
            head.append('import type { Pages } from "./connection";')
        lines += ["] satisfies RouteObject[];", ""]
        if any(page.parameters for page in pages):
            lines += [*_PART, ""]
        lines += [
            "/** The path of each page, from the page's parameters. */",
            "export const paths = {",
            *(f"  {name}: {paths[name]}," for name in sorted(paths)),
            "};",
        ]
        return "\n".join([*head, "", *lines]) + "\n"

    def home(self, frame: Element) -> Element | None:
        """The page where the application opens, which the frame's `home` names."""
        match frame.slots.get(HOME, ()):
            case (Placed(element=other),) if self.page(other):
                if other.parameters:
                    self.report(
                        frame.file,
                        frame.lines.get(HOME, frame.line),
                        f"slot {HOME} of {frame.kind.name} names {other.name}, which "
                        "takes parameters; the generator maps a home without "
                        "parameters, where the application opens",
                    )
                    return None
                return other
        return None

    def path(
        self, page: Element, value: Value, line: int
    ) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
        """A page's path: the texts between its parameters, and the parameters in
        the order written. A parameter that the path does not give is a problem."""
        match value:
            case Text(value=text):
                pieces, names = (text,), ()
            case InsertedText(pieces=pieces, values=values):
                if not all(
                    isinstance(held, NameValue)
                    and len(held.names) == 1
                    and any(p.name == held.names[0] for p in page.parameters)
                    for held in values
                ):
                    return None
                names = tuple(
                    held.names[0] for held in values if isinstance(held, NameValue)
                )
            case _:
                return None
        for index in range(len(names)):
            # A parameter is a whole part of the path, between two `/`.
            before, after = pieces[index], pieces[index + 1]
            if not before.endswith("/") or (after and not after.startswith("/")):
                return None
        for parameter in page.parameters:
            if parameter.name not in names:
                self.report(
                    page.file,
                    line,
                    f"the path of {page.name} gives no {parameter.name}; a page's "
                    "path gives each of its parameters",
                )
        return pieces, names

    def model(self) -> str:
        files = self.written()
        names: dict[str, str] = {
            name: "a type of every generated model" for name in MODEL_TYPES
        }
        lines: list[str] = []

        def claim(name: str, what: str, file: str, line: int) -> None:
            if _kept(name, True):
                self.report(
                    file,
                    line,
                    f"{what} takes the name `{name}` in the generated model, which "
                    "the language keeps for itself",
                )
            if names.setdefault(name, what) != what:
                self.report(
                    file,
                    line,
                    f"{what} and {names[name]} both take the name `{name}` in the "
                    "generated model",
                )

        for name in sorted(self.records):
            record = self.records[name]
            files.add(record.file)
            claim(name, f"the type of {name}", record.file, record.line)
            typed = "; ".join(
                f"readonly {f.name}: {self.fields.get((name, f.name), 'never')}"
                for f in record.fields
            )
            lines += [
                "",
                f"export type {name} = {{ {typed} }};"
                if typed
                else f"export type {name} = {EMPTY};",
            ]
            for held in record.fields:
                if held.name not in self.described.get(name, ()):
                    continue
                claim(
                    f"{name}_{held.name}",
                    f"field {held.name} of {name}",
                    held.file,
                    held.line,
                )
                label = _label(LabelValue(f"{name}.{held.name}", self.ui.label(held)))
                kind = self.ui.type(held)
                optional = "true" if kind.optional else "false"
                lines += [
                    "",
                    f"export const {name}_{held.name} = {{",
                    f"  name: {js(held.name)},",
                    f"  type: {{ kind: {js(kind.kind)}, optional: {optional} }},",
                    f"  label: {label},",
                    f"}} as const satisfies Field<keyof {name}>;",
                ]
            if name in self.keyed and len(record.key) == 1:
                claim(f"{name}_key", f"the key of {name}", record.file, record.line)
                keyed = f"record.{record.key[0].name}"
                if self.ui.type(record.key[0]).kind != "text":
                    keyed = f"String({keyed})"
                lines += [
                    "",
                    f"/** The identity of a record of {name}, as a text. */",
                    f"export function {name}_key(record: {name}): string {{",
                    f"  return {keyed};",
                    "}",
                ]
        for name in sorted(self.inputs):
            declared = self.inputs[name]
            files.add(declared.file)
            claim(name, f"the input {name}", declared.file, declared.line)
            owner = declared.record.name if declared.record else ""
            typed = "; ".join(
                f"readonly {f.name}: {self.fields.get((owner, f.name), 'never')}"
                for f in declared.fields
            )
            listed = ", ".join(f"{owner}_{f.name}" for f in declared.fields)
            lines += [
                "",
                f"export type {name} = {{ {typed} }};"
                if typed
                else f"export type {name} = {EMPTY};",
                "",
                f"export const {name} = {{",
                f"  name: {js(name)},",
                f"  fields: [{listed}],",
                f"}} as const satisfies Input<{name}>;",
            ]
        return "\n".join([self.header(files), "", _MODEL, *lines]) + "\n"

    def events_file(self) -> str:
        files = self.written()
        codes = {}
        for event in self.events.values():
            files.add(event.file)
            for code in event.codes:
                codes[code.name] = code
                if code.file:
                    files.add(code.file)
        for event in self.agreeing:
            files.add(event.file)
            files.update(code.file for code in event.codes if code.file)
        read = ", ".join(sorted({"Label", *self.sent}))
        for name in self.sent:
            files.add(self.records[name].file)
        lines = [
            self.header(files),
            f'import type {{ {read} }} from "./model";',
            "",
            "/** Each code that an event of the interface can report, with the code's arguments. */",
            "export interface Codes {",
            *(f"  {name}: {self.codes[name]};" for name in sorted(codes)),
            "}",
            "",
            "/** The message of each code: its label. */",
            "export const messages = {",
            *(
                f"  {name}: {_label(LabelValue(name, codes[name].label))},"
                for name in sorted(codes)
            ),
            "} as const satisfies { readonly [Code in keyof Codes]: Label };",
            "",
            _REFUSAL,
            "",
            "/** Each event that an element sends: its arguments, its response, and its refusals. */",
            "export interface Events {",
        ]
        for name in sorted(self.events):
            event = self.events[name]
            arguments, response = self.signatures[name]
            refusals = " | ".join(js(code.name) for code in event.codes)
            lines += [
                f"  {name}: {{",
                f"    readonly arguments: {arguments};",
                f"    readonly response: {response};",
                f"    readonly refusal: Refusal<{refusals or 'never'}>;",
                "  };",
            ]
        lines += ["}", "", _OUTCOME]
        return "\n".join(lines) + "\n"

    def connection(self) -> str:
        files = self.written()
        records: set[str] = set()
        reads = []
        hosts = False
        for name in sorted(self.states):
            read = self.states[name]
            match read.value:
                case StateValue(state=state):
                    file, line = state.file, state.line
                case HostValue(host=host):
                    file, line = host.description.file, host.line
                    hosts = True
            files.add(file)
            pages = self.readers.get(name, [])
            given = ""
            if any(page.parameters for page in pages):
                given = f"page: Pages[{js(pages[0].name or '')}]"
                if len(pages) > 1:
                    self.report(
                        file,
                        line,
                        f"the pages {listing(page.name or '' for page in pages)} read "
                        f"{name}, and one of them takes parameters; the generator "
                        "maps there a read of one page",
                    )
            typed = self.held(read, records)
            reads.append(f"  {name}({given}): Promise<Loaded<{typed}>>;")
        for event in (*self.events.values(), *self.agreeing):
            files.add(event.file)
        pages = sorted(
            (e for e in self.ui.declared if self.page(e) and e.parameters),
            key=lambda page: page.name or "",
        )
        lines = [
            self.header(files),
            'import type { Events, Outcome } from "./events";',
        ]
        if records:
            lines.append(
                f'import type {{ {", ".join(sorted(records))} }} from "./model";'
            )
        lines += [
            "",
            "/** What a read gave: the value, or nothing when the read failed. */",
            "export type Loaded<Value> =",
            "  | { readonly loaded: true; readonly value: Value }",
            "  | { readonly loaded: false };",
            "",
        ]
        if pages:
            lines += [
                "/** The parameters of each page that takes parameters, as the page's path gives them. */",
                "export interface Pages {",
            ]
            for page in pages:
                held = "; ".join(f"readonly {p.name}: string" for p in page.parameters)
                lines.append(f"  {page.name}: {{ {held} }};")
            lines += ["}", ""]
        shown = "each state and each value of the host" if hosts else "each state"
        taking = (
            " A read takes the parameters of the page that reads it." if pages else ""
        )
        beside = (
            "the parameters of the page that the sending element stands on, where "
            "the page takes parameters, and what the element's part holds for the "
            "event"
            if pages
            else "what the element's part holds for the event"
        )
        page = "readonly page?: Pages[keyof Pages]; " if pages else ""
        lines += [
            f"/** The reads of the pages: {shown} that a page shows.{taking} A read does not reject. */",
            "export interface Reads {",
            *reads,
            "}",
            "",
            f"/** What goes beside an event: {beside}. */",
            f"export type Beside = {{ {page}readonly held: unknown }};",
            "",
            "/** Sends an event with its arguments and with what goes beside it, and answers with its outcome. */",
            "export type Send = <Event extends keyof Events>(",
            "  event: Event,",
            '  arguments_: Events[Event]["arguments"],',
            "  beside: Beside,",
            ") => Promise<Outcome<Event>>;",
        ]
        return "\n".join(lines) + "\n"

    def parts_file(self) -> str:
        files = self.written()
        imports = Imports()
        blocks: list[str] = []
        for name in sorted(self.parts):
            part = self.parts[name]
            props = []
            ordered = sorted(part.props.items(), key=lambda p: p[1].order)
            for prop, found in ordered:
                required = not found.optional and found.users >= part.users
                props.append(f"readonly {prop}{'' if required else '?'}: {found.type}")
            if part.children and "children" in part.props:
                slot = part.props["children"]
                self.report(
                    slot.file,
                    slot.line,
                    f"the part {name} takes the elements that it holds as the prop "
                    "`children`, and a slot gives it a prop of that name too",
                )
            if part.children:
                required = part.required >= part.users
                given = (
                    f"({part.item}: {part.record}) => ReactNode"
                    if part.item
                    else "ReactNode"
                )
                props.append(f"readonly children{'' if required else '?'}: {given}")
                imports.add(PACKAGE, "react", "ReactNode", True)
                part.generic = part.generic or bool(part.item)
            text = " ".join(props)
            for word, module in _PART_TYPES.items():
                if re.search(rf"\b{word}\b", text):
                    imports.add(GENERATED, module, word, True)
            parameters = []
            if part.generic and re.search(rf"\b{part.record}\b", text):
                parameters.append(part.record)
                taken = part.record in PARTS_NAMES or part.record in _PART_TYPES
                if taken or _kept(part.record, True):
                    # The first prop whose type reads the name.
                    first = next(
                        found
                        for _, found in ordered
                        if re.search(rf"\b{part.record}\b", found.type)
                    )
                    self.report(
                        first.file,
                        first.line,
                        f"the part {name} names the type of its records "
                        f"`{part.record}`, after the name that its kind exposes, and "
                        "the generated descriptions of the parts keep that name for "
                        "another type",
                    )
            if part.event:
                parameters.append("Event extends keyof Events")
                imports.add(GENERATED, "./events", "Events", True)
            head = f"export type {name}Props"
            if parameters:
                head += f"<{', '.join(parameters)}>"
            if not props:
                blocks.append(f"{head} = {EMPTY};")
            elif len(props) == 1:
                blocks.append(f"{head} = {{ {props[0]} }};")
            else:
                listed = "\n".join(f"  {prop};" for prop in props)
                blocks.append(f"{head} = {{\n{listed}\n}};")
        for element in self.ui.elements:
            if element.id in {u for part in self.parts.values() for u in part.users}:
                files.add(element.kind.description.file)
        head = [self.header(files), *imports.lines()]
        return "\n\n".join(["\n".join(head), *blocks]) + "\n"

    def actions_file(self) -> str:
        files = self.written()
        lines = []
        label = False
        for name in sorted(self.actions):
            action = self.actions[name]
            files.add(action.description.file)
            typed = self.action_type(action) or ""
            label = label or "Label" in typed
            lines += ["", f"export type {pascal(action.name)} = ({typed}) => void;"]
        head = [self.header(files)]
        if label:
            head.append('import type { Label } from "./model";')
        return "\n".join([*head, *lines]) + "\n"


# The values of a slot that an element sets to `true`.
_TRUE = Flag(True)
# The message of the refusal that a reaction follows.
_MESSAGE = NameValue(("refusal", "message"))

# What the generator maps in a slot of each type, for the message about another form.
_MAPPED = {
    "text": "a text, whose insertions are names in scope",
    "bool": "`true` or `false`",
    "label": "a label with its id, its text, or both",
    "value": "a text, a field of the subject or of the draft, or a name in scope",
    "data_ref": "a field of the subject",
    "order": "a field of the subject",
    "input": "an input",
    "collection": "a state that holds the records of an entity, or a value of the host",
    "action": "an action with its value",
    "event": "one event with its arguments",
}

# The type of the items of a list that an element sets to an empty list.
_EMPTY_ITEM = {
    "text": "string",
    "value": "string",
    "label": "Label",
    "data_ref": "Field<keyof RECORD & string>",
    "order": "SortKey<RECORD>",
    "input": "Input<RECORD>",
}

# The module that declares each type that the props of a part read.
_PART_TYPES = {
    "Loaded": "./connection",
    "Outcome": "./events",
    "Field": "./model",
    "Input": "./model",
    "Label": "./model",
    "SortKey": "./model",
}

_MODEL = """\
/** A display label: its id, and its text where the model gives one. A text alone has no id. */
export type Label = { readonly id: string | null; readonly text: string | null };

/** The type of a field's values: a text or a whole number, and whether the value may be absent. */
export type FieldType = { readonly kind: "int" | "text"; readonly optional: boolean };

/** A field of a record: its name, its type, and its label. */
export type Field<Name extends string = string> = {
  readonly name: Name;
  readonly type: FieldType;
  readonly label: Label;
};

/** An input: its name and its fields, in the order declared. */
export type Input<Record> = {
  readonly name: string;
  readonly fields: readonly Field<keyof Record & string>[];
};

/** One sort key: a field of the record, ascending unless descending. */
export type SortKey<Record> = {
  readonly by: Field<keyof Record & string>;
  readonly descending: boolean;
};"""

_REFUSAL = """\
/** What a refusal carries: the code, the code's message, and the code's arguments. */
export type Refusal<Code extends keyof Codes = keyof Codes> = {
  readonly [Each in Code]: {
    readonly code: Each;
    readonly message: Label;
    readonly arguments: Codes[Each];
  };
}[Code];

/** The refusal of a code, with the code's message. */
export function refusal<Code extends keyof Codes>(code: Code, arguments_: Codes[Code]): Refusal<Code> {
  return { code, message: messages[code], arguments: arguments_ };
}"""

_OUTCOME = """\
/** The outcome of an event that was sent. */
export type Outcome<Event extends keyof Events> =
  | { readonly admitted: true; readonly response: Events[Event]["response"] }
  | { readonly admitted: false; readonly refusal: Events[Event]["refusal"] };"""


def _kept(name: str, typed: bool = False) -> bool:
    """Whether the generated code cannot take a name: a word of the language, or a
    value of the language that the code reads. typed says that the name is that of
    a type, which also cannot be a type of the language."""
    return name in RESERVED or name in VALUES or (typed and name in TYPES)


# What `routes.ts` holds for a parameter of a page in a path.
_PART = (
    "/**",
    " * A parameter of a page as one part of a path. Four values have no part that",
    " * leads to their page, and are an error: an address holds no empty part and no",
    " * part `.` or `..`, and React Router reads `%2F` in a part as `/`.",
    " */",
    "function part(value: string): string {",
    '  if (value === "" || value === "." || value === ".." || value.includes("%2F")) {',
    "    throw new Error(`a path cannot hold the parameter ${JSON.stringify(value)}`);",
    "  }",
    "  return encodeURIComponent(value);",
    "}",
)


def _routed(path: str) -> str:
    """A path as React Router compares it, in a route that tells the case of
    letters apart: a first or a last `/` makes no other path, and neither does the
    name of a parameter."""
    return "/" + re.sub(r"(?:^|(?<=/)):[^/]+", ":", path.strip("/"))


def _base(t: SlotType) -> str:
    """The word that decides where a slot goes: that of a list's items, for a list."""
    return t.item.name if t.name == "list" and t.item is not None else t.name


def _shown(t: SlotType) -> str:
    """A slot's type as a description writes it."""
    if t.name == "list" and t.item is not None:
        made = f"list[{_shown(t.item)}]"
    elif t.name == "or":
        made = " or ".join(_shown(option) for option in t.options)
    elif t.name == "item":
        made = f"item of {t.of}"
    else:
        made = t.name or "a value that the description gives in words"
    return f"{made}?" if t.optional else made


def _plain(t: Type) -> bool:
    """Whether a type is `text`, with no bound and no `?`."""
    return t.kind == "text" and not t.optional and t.length is None


def _read(read: Read) -> str:
    """A read in a message."""
    if isinstance(read.value, StateValue):
        return f"the state {read.name}"
    return f"the value {read.name} of the host"


def _piece(text: str) -> str:
    """A text between two insertions, as a template of the generated code holds
    it."""
    made = js(text)[1:-1].replace('\\"', '"')
    return made.replace("`", "\\`").replace("${", "\\${")


def _block(calls: list[str]) -> str:
    """Calls in order, as a block of the generated code."""
    return f"{{ {' '.join(f'{call};' for call in calls)} }}" if calls else "{}"


def _shape(t: Type) -> tuple:
    """What two types must share for the generated code to write them as one type.
    A record counts by its name: the generated model holds one type of each name.
    A loop reads the type and the items of each list in it, one level after another,
    as `Writer.ts` does."""
    levels = []
    while True:
        levels.append(
            (t.kind, t.optional, t.name, t.values, t.precision, t.scale, t.length)
        )
        if t.item is None:
            return tuple(levels)
        t = t.item


def _shapes(held: tuple[Parameter, ...]) -> list[tuple]:
    return [(p.name, _shape(p.type)) for p in held]


def _signature(held: tuple[Parameter, ...]) -> str:
    """Parameters, or the fields of a response, in a message."""
    return f"({', '.join(f'{p.name}: {_typed(p.type)}' for p in held)})"


def _place(file: str, line: int) -> str:
    return f"{file}:{line}"


def _item(t: Type) -> Type:
    """The type of the items of a list or a set, at any depth, or the type itself."""
    while t.item is not None:
        t = t.item
    return t


def _typed(t: Type) -> str:
    """A type of the model in a message. A loop reads the lists in it, as `Writer.ts`
    does: the type of the items first, and then each list around it."""
    lists: list[Type] = []
    while t.kind in ("list", "set") and t.item is not None:
        lists.append(t)
        t = t.item
    made = t.name or t.kind
    if t.kind == "text" and t.length is not None:
        made = f"text({t.length})"
    made = f"{made}?" if t.optional else made
    for around in reversed(lists):
        made = f"{around.kind}[{made}]"
        made = f"{made}?" if around.optional else made
    return made


def _label(label: LabelValue) -> str:
    """A label as the generated code writes it."""
    ident = "null" if label.id is None else js(label.id)
    text = "null" if label.text is None else js(label.text)
    return f"{{ id: {ident}, text: {text} }}"


def _attribute(name: str, text: str) -> str:
    """A text as an attribute of the markup."""
    if PLAIN.fullmatch(text):
        return f'{name}="{text}"'
    return f"{name}={{{js(text)}}}"


def _settings(project: Project) -> Settings:
    """The plugin's settings. One that is missing, is no text, or is not known is a
    problem at `vard.toml`."""
    given = project.settings
    for name in given:
        if name not in SETTINGS:
            raise Problem(project.file, 1, f"[plugins.react] has no setting `{name}`")
    found = {}
    for name in SETTINGS:
        value = given.get(name)
        if not isinstance(value, str) or not value.strip("/"):
            raise Problem(
                project.file,
                1,
                f"[plugins.react] needs `{name}`, a path as a text",
            )
        found[name] = value.rstrip("/")
    return Settings(**found)


def generate(project: Project) -> dict[str, str]:
    settings = _settings(project)
    return Writer(project.interface(), settings).files()


plugin = Plugin(generate)
