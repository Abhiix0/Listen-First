import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  /** Renders an honest, non-interactive control when the feature is not live. */
  unavailableReason?: string;
  children: ReactNode;
};

/**
 * Editorial button.
 *
 * When `unavailableReason` is set the control renders aria-disabled and
 * refuses activation, and the reason is exposed via title/aria-description.
 * It never pretends to start a flow it cannot start.
 */
export function Button({
  variant = "primary",
  unavailableReason,
  children,
  className = "",
  onClick,
  type = "button",
  ...rest
}: ButtonProps) {
  const base =
    "inline-flex items-center justify-center gap-2 rounded-full px-7 py-3 " +
    "font-body text-sm font-bold tracking-wide transition-colors " +
    "focus-visible:outline-2 focus-visible:outline-offset-3";

  const variants: Record<Variant, string> = {
    primary:
      "bg-forest-sand text-forest-deepest hover:bg-[#d3b88f] " +
      "aria-disabled:cursor-not-allowed aria-disabled:opacity-70",
    secondary:
      "border border-forest-mid/70 text-forest-cream hover:border-forest-sand " +
      "aria-disabled:cursor-not-allowed aria-disabled:opacity-70",
  };

  return (
    <button
      type={type}
      aria-disabled={unavailableReason ? true : undefined}
      title={unavailableReason ?? undefined}
      aria-description={unavailableReason}
      className={`${base} ${variants[variant]} ${className}`}
      onClick={
        unavailableReason
          ? undefined
          : (event) => {
              event.currentTarget.blur();
              onClick?.(event);
            }
      }
      {...rest}
    >
      {children}
    </button>
  );
}
