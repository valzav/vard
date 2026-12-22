import type { ButtonProps } from "../generated/parts";

export function Button({ title, onClick }: ButtonProps) {
  return <button type="button" onClick={onClick}>{title}</button>;
}
