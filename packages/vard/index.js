// Performs one case of `vard drive --cases` in a browser.

import { text } from "node:stream/consumers";
import { chromium, errors } from "playwright";
import { read, Unsupported } from "./reading.js";

/** A way in which the interface did not perform the case. */
class Problem extends Error {}

/** @type {typeof import("./index.js").perform} */
export async function perform(project) {
  const plan = JSON.parse(await text(process.stdin));
  let reading;
  try {
    reading = read(plan, project.texts ?? {});
  } catch (error) {
    if (!(error instanceof Unsupported)) throw error;
    // Vard shows stderr and reports the case as not checked.
    console.error(error.message);
    process.exitCode = 1;
    return;
  }
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    if (project.timeout !== undefined) page.setDefaultTimeout(project.timeout);
    console.log(JSON.stringify(await performed(page, project, plan.case, reading)));
  } finally {
    await browser.close();
  }
}

async function performed(page, project, given, { path, presses, form, refusal, tables }) {
  const dialog = page.getByRole("dialog", { name: form.title, exact: true });
  let answer;
  try {
    if (given.sends.actor !== undefined) await project.signIn(page, given.sends.actor);
    await page.goto(new URL(path, project.url).href);
    for (const title of presses) {
      await within(page.getByRole("button", { name: title, exact: true }).click(), `the page has no button "${title}" that can be pressed`);
    }
    await within(dialog.waitFor(), `no dialog "${form.title}" opens`);
    for (const { label, value } of form.fills) {
      await within(dialog.getByLabel(label, { exact: true }).fill(value), `the form "${form.title}" has no input "${label}" that can be filled`);
    }
    answer = await submitted(page, dialog, form, project, given.sends.event);
  } catch (error) {
    if (!(error instanceof Problem)) throw error;
    return { problems: [error.message] };
  }

  // Vard judges an outcome other than the case's, and the page then shows another state.
  const checks = [];
  if (given.outcome === "admitted" && answer.response) {
    checks.push(within(dialog.waitFor({ state: "hidden" }), `the form "${form.title}" stays open after its event succeeded`));
    checks.push(...tables.map((table) => shows(page, table)));
  } else if (given.outcome === "refused" && answer.refused !== undefined) {
    checks.push(within(page.getByText(refusal, { exact: true }).first().waitFor(), `the page does not show the refusal "${refusal}"`));
  }
  const problems = [];
  for (const { reason } of (await Promise.allSettled(checks)).filter(({ status }) => status === "rejected")) {
    if (!(reason instanceof Problem)) throw reason;
    problems.push(reason.message);
  }
  return problems.length ? { ...answer, problems } : answer;
}

/** Submits the form, and gives the implementation's answer, or that the form stopped the attempt. */
async function submitted(page, dialog, form, project, event) {
  const requests = [];
  const answered = new Promise((resolve, reject) => {
    page.on("request", (request) => {
      const read = request.response().then((response) => response && project.answer(response, event));
      requests.push(read);
      read.then((answer) => answer && resolve(answer), reject);
    });
  });
  const button = `"${form.submit}" of the form "${form.title}"`;
  await within(dialog.getByRole("button", { name: form.submit, exact: true }).click(), `there is no button ${button} that can be pressed`);

  // The browser submits no form with an invalid input, unless the form has `novalidate`. An
  // answer may mark an input too, so the form stopped the attempt only when no request sent it.
  const invalid = dialog.locator('form:not([novalidate]) :invalid, [aria-invalid="true"]').first();
  const stopped = within(invalid.waitFor(), `pressing ${button} sends no ${event}`).then(async () => {
    const answers = await Promise.all(requests);
    return answers.find(Boolean) ?? { stopped: true };
  });
  return Promise.race([answered, stopped]);
}

/** Waits until the one table with these columns shows these rows, in any order. */
async function shows(page, { columns, rows }) {
  const expected = JSON.stringify(rows.map((row) => JSON.stringify(row)).sort());
  await within(page.waitForFunction(compared, { columns, expected }), async () => {
    const found = await page.evaluate(compared, { columns });
    const named = columns.map((column) => `"${column}"`).join(", ");
    if (found.length !== 1) return `the page has ${found.length} tables with the columns ${named}, and not one`;
    return `the table with the columns ${named} shows ${found[0]}, and not ${expected}`;
  });
}

/**
 * Runs in the page. Gives whether the one table with the columns shows the expected rows, or
 * without them the rows of each such table. It reads the whole table at once, so a render
 * between two reads cannot mix two states.
 */
function compared({ columns, expected }) {
  const found = [];
  for (const table of document.querySelectorAll("table")) {
    // `textContent` keeps the case of a text that a style shows in capitals.
    const [head, ...rows] = [...table.rows].map((row) => [...row.cells].map((cell) => cell.textContent.trim()));
    const places = columns.map((column) => (head ?? []).indexOf(column));
    if (places.includes(-1)) continue;
    found.push(JSON.stringify(rows.map((row) => JSON.stringify(places.map((place) => row[place]))).sort()));
  }
  return expected === undefined ? found : found.length === 1 && found[0] === expected;
}

/** The result of an action in the page. When it does not come in time, the case has the problem. */
async function within(action, problem) {
  try {
    return await action;
  } catch (error) {
    if (!(error instanceof errors.TimeoutError)) throw error;
    throw new Problem(typeof problem === "string" ? problem : await problem());
  }
}
