import type { TableToolbarProps } from "../generated/parts";

export function TableToolbar({ children }: TableToolbarProps) {
  return <div role="toolbar">{children}</div>;
}
