import type { Page, Response } from "playwright";

/** What the interface did with an attempt, as the perform command of `vard drive` answers it. */
export type Answer = (
  | { readonly response: Readonly<Record<string, unknown>> }
  | { readonly refused: string }
) & {
  /** Host values as the implementation had them. */
  readonly host?: Readonly<Record<string, unknown>>;
  /** The effects that the implementation performed. */
  readonly effects?: readonly string[];
};

/** What the package cannot know of an application. */
export interface Project {
  /** The address at which the running application serves its pages. */
  readonly url: string;
  /** Makes the browser act as the actor. It is not called for an attempt without an actor. */
  signIn(page: Page, actor: string): Promise<void>;
  /**
   * Reads a response that the page got after the form was submitted. Gives the implementation's
   * answer to the event, or null when the response answers another request.
   */
  answer(response: Response, event: string): Promise<Answer | null>;
  /**
   * The texts that the interface shows where the specification gives none, or gives another:
   * of a field under `Entity.field`, and of a refusal under its code.
   */
  readonly texts?: Readonly<Record<string, string>>;
  /** How long to wait for each thing that the page must show, in milliseconds. Playwright's default without it. */
  readonly timeout?: number;
}

/** Reads one case from stdin, performs it in a browser, and prints the answer that `vard drive --cases` reads. */
export function perform(project: Project): Promise<void>;
