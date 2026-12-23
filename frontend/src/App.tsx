import { useCallback, useState } from "react";
import { FloatingNav, type ScreenId } from "./components/FloatingNav";
import { BriefingScreen } from "./screens/BriefingScreen";
import { SessionScreen } from "./screens/SessionScreen";
import { WelcomeScreen } from "./screens/WelcomeScreen";
import { beginConversation } from "./integration/conversation";
import { readStoredSessionId } from "./session/sessionStore";

/**
 * Screen shell: skip link, floating navigation, active screen.
 *
 * Screens are swapped by state (no router dependency in the prototype). On
 * navigation, focus moves to the incoming screen's main landmark so keyboard
 * and screen-reader users land somewhere meaningful. The only persisted
 * value is the opaque server session id, used to offer resuming — the
 * authoritative snapshot still comes from the backend on load.
 */
export default function App() {
  const [screen, setScreen] = useState<ScreenId>("welcome");
  const [sessionId, setSessionId] = useState<string | null>(() =>
    readStoredSessionId(),
  );

  const navigate = useCallback((next: ScreenId) => {
    setScreen(next);
    requestAnimationFrame(() => {
      document.getElementById("main-content")?.focus();
    });
  }, []);

  const beginConversationFromBriefing = useCallback(async () => {
    const result = await beginConversation();
    if (!result.available) {
      return false;
    }
    setSessionId(result.session.session_id);
    navigate("session");
    return true;
  }, [navigate]);

  const handleSessionStarted = useCallback((id: string) => {
    setSessionId((prev) => (prev === id ? prev : id));
  }, []);

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>
      <FloatingNav active={screen} onNavigate={navigate} />

      {screen === "welcome" && (
        <WelcomeScreen onMeetMargaret={() => navigate("briefing")} />
      )}
      {screen === "briefing" && (
        <BriefingScreen
          onBack={() => navigate("welcome")}
          onBegin={beginConversationFromBriefing}
        />
      )}
      {screen === "session" && (
        <SessionScreen
          sessionId={sessionId}
          onSessionStarted={handleSessionStarted}
        />
      )}
    </div>
  );
}
