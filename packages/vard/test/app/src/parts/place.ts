import { createContext } from "react";

/** Where a `Field` stands: in the header of a table, in the row of a record, or in a form. */
export type Place =
  | { readonly in: "header" }
  | { readonly in: "row"; readonly record: { readonly [field: string]: unknown } }
  | { readonly in: "form" };

export const PlaceContext = createContext<Place>({ in: "form" });
