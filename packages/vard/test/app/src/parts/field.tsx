import { useContext } from "react";
import type { FieldProps } from "../generated/parts";
import { textOf } from "../texts";
import { PlaceContext } from "./place";

export function Field({ of, help }: FieldProps) {
  const place = useContext(PlaceContext);
  if (place.in === "header") return <th>{textOf(of.label)}</th>;
  if (place.in === "row") return <td>{String(place.record[of.name] ?? "")}</td>;
  return (
    <p>
      <label htmlFor={of.name}>{textOf(of.label)}</label>
      <input id={of.name} name={of.name} required={!of.type.optional} />
      {help ? <small>{textOf(help)}</small> : null}
    </p>
  );
}
