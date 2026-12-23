import { useCallback, useState } from "react";
import { FloatingNav, type ScreenId } from "./components/FloatingNav";
import { BriefingScreen } from "./screens/BriefingScreen";
import { WelcomeScreen } from "./screens/WelcomeScreen";

/**
 * Screen shell: skip link, floating navigation, active screen.
 *
 * Screens are swapped by state (no router dependency in the prototype).
 * On navigation, focus moves to the incoming screen's main landmark so
 * keyboard and screen-reader users land somewhere meaningful.
 */
export default function App() {
  const [screen, setScreen] = useState<ScreenId>("welcome");

  const navigate = useCallback((next: ScreenId) => {
    setScreen(next);
    requestAnimationFrame(() => {
      document
        .getElementById("main-content")
        ?.focus({ preventScroll: false });
    });
  }, []);

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>
      <FloatingNav active={screen} onNavigate={navigate} />

      {screen === "welcome" ? (
        <WelcomeScreen onMeetMargaret={() => navigate("briefing")} />
      ) : (
        <BriefingScreen onBack={() => navigate("welcome")} />
      )}
    </div>
  );
}
