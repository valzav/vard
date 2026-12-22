// Reads one case of the plan of `vard cases` into what a browser does and what the page must
// show. It opens no browser, so a case that the package does not support stops here.

/** A case that the package cannot perform. It is not a failure of the interface. */
export class Unsupported extends Error {}

/** Reads the document that `vard drive --cases` gives the perform command. */
export function read({ elements, case: given }, texts) {
  const byId = new Map(elements.map((element) => [element.id, element]));

  const unsupported = (element, what) => {
    throw new Unsupported(`${element.file}:${element.line}: the package vard does not support ${what}`);
  };

  // A page opens by its path, so the elements before the last page need no gesture.
  const steps = given.path.map((step) => ({ ...step, element: byId.get(step.element) }));
  const start = steps.findLastIndex((step) => kind(step.element) === "page");
  if (start < 0) unsupported(steps[0].element, "a path that starts at no page");
  if (given.shown) unsupported(steps.at(-1).element, "a view of another state");
  for (const { element, parameters } of steps) {
    if (element.when || element.conditional) unsupported(element, "an element or a slot under `when`");
    if (parameters) unsupported(element, `a ${kind(element)} with parameters`);
  }
  const page = steps[start];

  const last = steps.at(-1);
  const presses = [];
  for (const { element } of steps.slice(start + 1, -1)) {
    switch (kind(element)) {
      case "table":
        break;
      case "section":
        if (element.slots.collapsed) unsupported(element, "a collapsed section");
        break;
      case "button":
        if (element.slot === "row_buttons") unsupported(element, "a button of a row");
        if (element.slots.confirm) unsupported(element, "a confirmation");
        presses.push(text(element, "title"));
        break;
      default:
        unsupported(element, `the kind \`${kind(element)}\` on the way to a form`);
    }
  }

  return {
    path: text(page.element, "path"),
    presses,
    form: form(last),
    refusal: given.refusal && (texts[given.refusal.code] ?? given.refusal.message ?? missing(given.refusal.code)),
    tables: given.outcome === "admitted" ? tables(page.element) : [],
  };

  /** The name of a kind in the description WebUI, which the package knows. */
  function kind(element) {
    const [description, name] = element.kind.split(".");
    if (description !== "WebUI") unsupported(element, `the kind \`${element.kind}\`, only those of WebUI`);
    return name;
  }

  /** A text that a slot holds without an insertion. */
  function text(element, slot) {
    const value = element.slots[slot];
    if (typeof value !== "string") unsupported(element, `a ${kind(element)} whose \`${slot}\` is not a plain text`);
    return value;
  }

  function missing(id) {
    throw new Unsupported(`the specification gives \`${id}\` no text; give the text that the interface shows in \`texts\``);
  }

  /** The text that the interface shows for a field. */
  function label(field) {
    const id = `${field.of}.${field.field}`;
    return texts[id] ?? field.label ?? missing(id);
  }

  function form({ element, with: exposed }) {
    if (kind(element) !== "form") unsupported(element, `an event that a ${kind(element)} sends`);
    if (element.slots.dialog !== true) unsupported(element, "a form that is not a dialog");
    if (element.slots.values) unsupported(element, "a form that edits a record");
    const inputs = element.slots.input.flatMap((input) => input.fields);
    const controls = element.slots.content.map(({ element: id }) => byId.get(id));
    for (const control of controls) {
      if (!["field", "fields"].includes(kind(control))) unsupported(control, `a ${kind(control)} in a form`);
      // `help` and `placeholder` change neither the input's label nor how a person fills it.
      const other = Object.entries(control.slots).find(
        ([slot, value]) => !["of", "input", "help", "placeholder"].includes(slot) && value !== false,
      );
      if (other) unsupported(control, `the slot \`${other[0]}\` of a ${kind(control)} in a form`);
    }
    const fills = Object.entries(exposed ?? {}).flatMap(([, value]) => {
      if (!value.fields) unsupported(element, "a form whose event reads more than its draft");
      return Object.entries(value.fields).map(([name, filled]) => {
        const field = inputs.find((input) => input.field === name);
        plain(element, field);
        return { label: label(field), value: filled === null ? "" : String(filled) };
      });
    });
    return { title: text(element, "title"), submit: text(element, "submit"), fills };
  }

  function plain(element, field) {
    if (!["text", "int"].includes(field.type)) {
      unsupported(element, `the field \`${field.of}.${field.field}\` of type ${field.type}`);
    }
  }

  /** What each table below an element must show after the event. */
  function tables(element) {
    return element.slots.content.flatMap(({ element: id, when }) => {
      const child = byId.get(id);
      if (when || child.when || child.conditional) unsupported(child, "an element or a slot under `when`");
      switch (kind(child)) {
        case "button":
          return [];
        case "section":
          if (child.slots.collapsed) unsupported(child, "a collapsed section");
          return tables(child);
        case "table":
          return [table(child)];
        default:
          return unsupported(child, `a ${kind(child)} on the page of a case`);
      }
    });
  }

  function table(element) {
    if (!given.after) {
      unsupported(element, "a table after a case that states no state after, as a step of a journey");
    }
    if (Object.keys(given.response).length) unsupported(element, "a table after an event with a response");
    if (element.slots.page_size) unsupported(element, "a table with pages");
    const records = given.after[element.slots.rows?.state];
    if (!records) unsupported(element, "a table whose rows are not a state");
    // The page shows an empty table in a way that the description leaves open.
    if (!Object.keys(records).length) unsupported(element, "a table without records after the event");

    const fields = element.slots.columns.map(({ element: id }) => {
      const column = byId.get(id);
      const other = Object.entries(column.slots).find(([slot, value]) => slot !== "of" && value !== false);
      if (other) unsupported(column, `the slot \`${other[0]}\` of a column`);
      if (!column.slots.of?.field) unsupported(column, "a column that is not a field of the record");
      plain(column, column.slots.of);
      return column.slots.of;
    });
    // A record stands under its identity, and the identity is the one field that it leaves out
    // and that is not optional. A state whose key has several fields lists whole records.
    const rows = Object.entries(records).map(([key, record]) =>
      fields.map((field) => {
        if (field.field in record) return String(record[field.field]);
        if (field.optional) return element.slots.no_value === undefined ? "" : text(element, "no_value");
        return key;
      }),
    );
    return { columns: fields.map(label), rows };
  }
}
