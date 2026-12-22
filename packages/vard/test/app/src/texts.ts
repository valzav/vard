import type { Label } from "./generated/model";

/** The texts of the labels to which the specification gives none. */
const texts: { readonly [id: string]: string } = { "Tenant.tenant": "Name" };

export function textOf(label: Label): string {
  return label.text ?? texts[label.id ?? ""] ?? "";
}
