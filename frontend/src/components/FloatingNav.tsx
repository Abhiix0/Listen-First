import { CircleSlash2 } from "lucide-react";

export type ScreenId = "welcome" | "briefing";

type NavItem = {
  id: ScreenId;
  label: string;
  available: true;
} | {
  id: string;
  label: string;
  available: false;
  note: string;
};

/**
 * Floating navigation.
 *
 * Only screens that exist are offered as links. Sections that arrive in later
 * phases render as clearly non-interactive, aria-disabled buttons with a
 * short reason — never inert anchors.
 */
const ITEMS: NavItem[] = [
  { id: "welcome", label: "Welcome", available: true },
  { id: "briefing", label: "Briefing", available: true },
  {
    id: "conversation",
    label: "Conversation",
    available: false,
    note: "Opens once the live conversation phase is connected.",
  },
  {
    id: "feedback",
    label: "Feedback",
    available: false,
    note: "Available after a conversation has finished.",
  },
];

export function FloatingNav({
  active,
  onNavigate,
}: {
  active: ScreenId;
  onNavigate: (screen: ScreenId) => void;
}) {
  return (
    <nav aria-label="Sections" className="fixed inset-x-0 top-4 z-50">
      <ul className="mx-auto flex w-fit max-w-[94vw] items-center gap-1 rounded-full border border-forest-mid/40 bg-forest-deepest/85 px-2 py-1.5 backdrop-blur-md">
        {ITEMS.map((item) =>
          item.available ? (
            <li key={item.id}>
              <button
                type="button"
                aria-current={active === item.id ? "page" : undefined}
                onClick={() => onNavigate(item.id as ScreenId)}
                className={`rounded-full px-4 py-2 font-body text-sm font-medium transition-colors ${
                  active === item.id
                    ? "bg-forest-sand text-forest-deepest"
                    : "text-forest-sage hover:text-forest-cream"
                }`}
              >
                {item.label}
              </button>
            </li>
          ) : (
            <li key={item.id}>
              <button
                type="button"
                aria-disabled="true"
                title={item.note}
                aria-description={item.note}
                className="flex cursor-not-allowed items-center gap-1.5 rounded-full px-4 py-2 font-body text-sm text-forest-sage/55"
              >
                <CircleSlash2 aria-hidden="true" className="h-3.5 w-3.5" />
                {item.label}
              </button>
            </li>
          ),
        )}
      </ul>
    </nav>
  );
}
