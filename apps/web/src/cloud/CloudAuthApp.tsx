import { AuthProvider, useAuth } from "react-oidc-context";
import type { AuthProviderProps } from "react-oidc-context";
import { CloudIngestApp } from "./CloudIngestApp";
import { useEffect, useRef, useState } from "react";
import { LoginPage } from "./LoginPage";
import { AccountDeletionPage } from "./AccountDeletionPage";

const deletionKey = "reverie.accountDeletionNotice";
type DeletionNotice = "pending" | "complete";
function readDeletionNotice(): DeletionNotice | null {
  try {
    const value = sessionStorage.getItem(deletionKey);
    return value === "pending" || value === "complete" ? value : null;
  } catch { return null; }
}

// Cognito returns invalid_request / "User is not enabled" for disabled users.
// In reverie, account disabling is part of the deletion workflow.
function isDisabledAccountError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const details = error as { error_description?: unknown; message?: unknown };
  return [details.error_description, details.message].some(value =>
    typeof value === "string" && /(?:^|:\s*)user is not enabled[.!]?\s*$/i.test(value.trim())
  );
}

function saveDeletionNotice(notice: DeletionNotice) {
  try { sessionStorage.setItem(deletionKey, notice); } catch { /* state still protects this view */ }
}

const region = import.meta.env.VITE_COGNITO_REGION as string | undefined;
const poolId = import.meta.env.VITE_COGNITO_USER_POOL_ID as string | undefined;
const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID as string | undefined;
const cognitoDomain = import.meta.env.VITE_COGNITO_DOMAIN as string | undefined;

export function AuthenticatedCloud() {
  const auth = useAuth();
  const [isRedirecting, setIsRedirecting] = useState(false);
  const [signInError, setSignInError] = useState(false);
  const signInPending = useRef(false);
  const [deletionNotice, setDeletionNotice] = useState(readDeletionNotice);
  const [leavingDeletion, setLeavingDeletion] = useState(false);
  const [logoutError, setLogoutError] = useState(false);
  useEffect(() => {
    if (auth.isAuthenticated || !isDisabledAccountError(auth.error)) return;
    setDeletionNotice("pending");
    saveDeletionNotice("pending");
  }, [auth.error, auth.isAuthenticated]);

  async function accountDeleted(complete: boolean) {
    const notice = complete ? "complete" : "pending";
    setDeletionNotice(notice);
    saveDeletionNotice(notice);
    try { await auth.removeUser(); } catch { /* keep the workspace hidden; retry on exit */ }
  }
  async function leaveDeletionPage() {
    setLeavingDeletion(true);
    setLogoutError(false);
    try {
      await auth.removeUser();
      try { sessionStorage.removeItem(deletionKey); } catch { /* storage may be unavailable */ }
      if (cognitoDomain && clientId) {
        const callback = encodeURIComponent(window.location.origin + "/");
        window.location.assign(`${cognitoDomain}/logout?client_id=${encodeURIComponent(clientId)}&logout_uri=${callback}`);
      } else { setDeletionNotice(null); }
    } catch { setLogoutError(true); }
    finally { setLeavingDeletion(false); }
  }
  async function signIn() {
    if (signInPending.current) return;
    signInPending.current = true;
    setIsRedirecting(true);
    setSignInError(false);
    try {
      await auth.signinRedirect({ extraQueryParams: { identity_provider: "Google" } });
    } catch (error) {
      if (isDisabledAccountError(error)) {
        setDeletionNotice("pending");
        saveDeletionNotice("pending");
      } else {
        setSignInError(true);
      }
    } finally {
      signInPending.current = false;
      setIsRedirecting(false);
    }
  }
  if (deletionNotice) {
    return <AccountDeletionPage complete={deletionNotice === "complete"}
      onReturn={() => void leaveDeletionPage()} busy={leavingDeletion} error={logoutError} />;
  }
  if (auth.isLoading || auth.activeNavigator || !auth.isAuthenticated) {
    return <LoginPage onSignIn={() => void signIn()}
      isLoading={auth.isLoading || Boolean(auth.activeNavigator) || isRedirecting}
      error={auth.error || signInError ? "We couldn’t complete sign-in. Please try again with Google." : undefined} />;
  }
  async function signOut() {
    // Remove this browser's session before redirecting to Cognito's logout endpoint.
    await auth.removeUser();
    if (!cognitoDomain || !clientId) return;
    const callback = encodeURIComponent(window.location.origin + "/");
    window.location.assign(`${cognitoDomain}/logout?client_id=${encodeURIComponent(clientId)}&logout_uri=${callback}`);
  }
  // Sign out lives in the sidebar Settings panel (issue #7 removed the top-right bar).
  return <CloudIngestApp
    key={auth.user?.profile.sub ?? "anonymous"}
    accountEmail={auth.user?.profile.email}
    onSignOut={signOut}
    onAccountDeleted={accountDeleted}
  />;
}

export function CloudAuthApp() {
  if (!region || !poolId || !clientId || !cognitoDomain) {
    return <LoginPage onSignIn={() => {}} disabled
      error="Sign-in isn’t available right now. Missing VITE_COGNITO_* configuration. Please contact the app maintainer." />;
  }
  const oidcConfig: AuthProviderProps = {
    authority: `https://cognito-idp.${region}.amazonaws.com/${poolId}`,
    client_id: clientId,
    redirect_uri: `${window.location.origin}/`,
    response_type: "code",
    scope: "openid email profile",
    onSigninCallback: () => window.history.replaceState({}, document.title, window.location.pathname),
  };
  return <AuthProvider {...oidcConfig}><AuthenticatedCloud /></AuthProvider>;
}
