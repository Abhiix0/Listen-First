import type { ReactNode } from "react";

/**
 * Content container with fluid gutters tuned for ~360 / ~768 / ~1440 viewports.
 * `wide` relaxes the measure for portrait-led compositions.
 */
export function ResponsiveContainer({
  children,
  wide = false,
  className = "",
}: {
  children: ReactNode;
  wide?: boolean;
  className?: string;
}) {
  return (
    <div
      className={`mx-auto w-full px-5 sm:px-8 lg:px-12 ${
        wide ? "max-w-6xl" : "max-w-3xl"
      } ${className}`}
    >
      {children}
    </div>
  );
}
