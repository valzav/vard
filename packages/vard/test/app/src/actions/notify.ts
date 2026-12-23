import type { Notify } from "../generated/actions";
import { textOf } from "../texts";

export const notify: Notify = (message) => {
  document.getElementById("message")!.textContent = textOf(message);
};
