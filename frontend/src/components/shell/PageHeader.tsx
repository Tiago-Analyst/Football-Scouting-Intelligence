import type { ReactNode } from "react";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="space-y-1.5">
        {eyebrow ? (
          <p className="flex items-center gap-2 font-mono text-[11px] tracking-widest text-subtle uppercase">
            <span aria-hidden="true" className="size-1.5 bg-accent" />
            {eyebrow}
          </p>
        ) : null}
        <h1 className="text-[1.75rem] leading-[1.1] font-semibold tracking-[-0.025em] text-balance sm:text-4xl">
          {title}
        </h1>
        {description ? (
          <p className="max-w-2xl pt-1 text-[0.9375rem] leading-relaxed text-muted">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  );
}
