import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { api, ApiError, call, setCsrf } from "./api/client";
import { queryClient } from "./query/query";
import { Boundary, NotRunning, loaded } from "./shell/Broken";
import { href, navigate } from "./shell/router";
import { Shell } from "./shell/Shell";
import { signedOut } from "./shell/leave";
import type { Session } from "./shell/Auth";
import { Wordmark } from "./ui/Frame";
import { LostPage } from "./ui/Trouble";
import { Button } from "./ui/Button";
import { ownDrafts } from "./ui/drafts";

// Signing in is needed once per session: its code loads only then.
const Auth = lazy(() => loaded(() => import("./shell/Auth")));

/** Before anyone is signed in the header has only the name of chai. */
function Outside({ children }: { children: ReactNode }) {
  return (
    <>
      <header className="ch-top">
        <Wordmark alt="Chai" />
      </header>
      <Boundary page="outside">{children}</Boundary>
    </>
  );
}

/** The session: signing in, or the workspace in its frame. */
export default function App() {
  const [session, setSession] = useState<Session | null>(null),
    [error, setError] = useState<unknown>(null);
  /** Take the session, with the drafts of its workspace and no others. */
  const enter = useCallback((session: Session) => {
    if (session.workspace && ownDrafts(session.workspace))
      return location.reload();
    setCsrf(session.csrf_token || "", session.workspace, session.device);
    setSession(session);
  }, []);
  const bootstrap = useCallback(async () => {
    try {
      setError(null);
      enter((await call(api.GET("/api/v1/auth/session"))) as Session);
    } catch (e) {
      setError(e);
    }
  }, [enter]);
  useEffect(() => {
    void bootstrap();
    const expired = () => {
      setCsrf("");
      queryClient.clear();
      setSession({ configured: true, authenticated: false });
    };
    window.addEventListener("chai:unauthorized", expired);
    return () => window.removeEventListener("chai:unauthorized", expired);
  }, [bootstrap]);
  const signOut = useCallback(() => {
    void call(api.POST("/api/v1/auth/logout")).then(
      signedOut,
      (error: unknown) => {
        // It had ended already. Without an answer nobody is signed out.
        if (error instanceof ApiError && error.status === 401) signedOut();
        else void bootstrap();
      },
    );
  }, [bootstrap]);
  if (error)
    return (
      <Outside>
        <main className="ch-main">
          {error instanceof ApiError ? (
            <LostPage
              title="Chai could not open"
              action={
                <Button main onClick={bootstrap}>
                  Try again
                </Button>
              }
            >
              {error.message}
            </LostPage>
          ) : (
            <NotRunning onBack={bootstrap} />
          )}
        </main>
      </Outside>
    );
  // The page stays empty for the moment the session takes to read.
  if (!session) return <main className="ch-main" aria-busy="true" />;
  if (!session.authenticated)
    return (
      <Outside>
        <Suspense fallback={<main className="ch-main" aria-busy="true" />}>
          <Auth
            configured={session.configured}
            setupCode={!!session.setup_code}
            onSuccess={(value) => {
              // A new installation starts with the first steps.
              if (!session.configured)
                navigate(href("setup"), { replace: true });
              enter(value);
            }}
          />
        </Suspense>
      </Outside>
    );
  return <Shell onSignOut={signOut} demo={!!session.demo} />;
}
