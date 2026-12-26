import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

interface Props {
  summary: ReactNode;
  /** For the whole box. */
  className?: string;
  /** For the line that opens it, on top of its own. */
  summaryClassName?: string;
  open?: boolean;
  children: ReactNode;
}

/**
 * A part that is folded away, with an arrow that says so and turns when it opens. The one way to
 * fold anything here: a line styled by hand loses the browser's own mark, and reads as a label.
 */
export function Disclosure({ summary, className, summaryClassName = "", open, children }: Props) {
  return (
    <details className={className} open={open}>
      <summary className={`flex min-h-11 cursor-pointer items-center gap-2 text-sm font-bold text-brand-navy ${summaryClassName}`}>
        <ChevronRight
          size={18}
          aria-hidden="true"
          className="shrink-0 transition-transform motion-reduce:transition-none [details[open]>summary>&]:rotate-90"
        />
        <span>{summary}</span>
      </summary>
      {children}
    </details>
  );
}
