import type { PageProps } from "../generated/parts";

export function Page({ title, intro, children }: PageProps) {
  return (
    <main>
      <h1>{title.join(" ")}</h1>
      <p>{intro}</p>
      {children}
    </main>
  );
}
