import { type FormEvent, useEffect, useId, useRef } from "react";
import type { Events } from "../generated/events";
import type { FormDialogProps } from "../generated/parts";
import { PlaceContext } from "./place";

export function FormDialog<Record, Event extends keyof Events>(props: FormDialogProps<Record, Event>) {
  const { title, submit, sends, onSuccess, onRefused, onClose, children } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => dialog.current?.showModal(), []);

  async function submitted(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const draft = Object.fromEntries(new FormData(event.currentTarget)) as Partial<Record>;
    const outcome = await sends({ draft });
    if (outcome?.admitted) {
      onSuccess?.(outcome.response);
      onClose();
    } else if (outcome) {
      onRefused?.(outcome.refusal);
    }
  }

  return (
    <dialog ref={dialog} aria-labelledby={heading} onClose={onClose}>
      <h2 id={heading}>{title}</h2>
      <form onSubmit={submitted}>
        <PlaceContext value={{ in: "form" }}>{children}</PlaceContext>
        <button type="submit">{submit}</button>
      </form>
    </dialog>
  );
}
