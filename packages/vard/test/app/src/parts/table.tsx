import { Children, isValidElement } from "react";
import type { TableProps } from "../generated/parts";
import { Field } from "./field";
import { PlaceContext } from "./place";

export function Table<Row>({ rows, rowKey, order, empty, failed, children }: TableProps<Row>) {
  const parts = Children.toArray(children);
  const isColumn = (part: unknown) => isValidElement(part) && part.type === Field;
  const columns = parts.filter(isColumn);
  if (!rows.loaded) return <p>{failed}</p>;
  const sorted = [...rows.value].sort((one, other) => {
    for (const { by, descending } of order) {
      const compared = String(one[by.name]).localeCompare(String(other[by.name]));
      if (compared) return descending ? -compared : compared;
    }
    return 0;
  });
  return (
    <>
      {parts.filter((part) => !isColumn(part))}
      <table>
        <thead>
          <tr><PlaceContext value={{ in: "header" }}>{columns}</PlaceContext></tr>
        </thead>
        <tbody>
          {sorted.map((record) => (
            <tr key={rowKey(record)}><PlaceContext value={{ in: "row", record: record as { readonly [field: string]: unknown } }}>{columns}</PlaceContext></tr>
          ))}
        </tbody>
      </table>
      {sorted.length ? null : <p>{empty}</p>}
    </>
  );
}
