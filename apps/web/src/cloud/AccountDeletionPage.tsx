import { Icon } from "../components/Icon";
import "./login.css";

type Props = { complete: boolean; onReturn: () => void; busy?: boolean; error?: boolean };

export function AccountDeletionPage({ complete, onReturn, busy = false, error = false }: Props) {
  return (
    <div className="login-page">
      <header className="login-header">
        <span className="login-brand"><Icon name="leaf" size={29} /> reverie.</span>
        <span>A LITTLE SPACE FOR YOURSELF</span>
      </header>
      <main className="account-deletion-page-main">
        <section className="account-deletion-page-content" aria-labelledby="account-deletion-heading">
          <span className="account-deletion-page-icon"><Icon name={complete ? "check" : "clock"} size={32} /></span>
          <h1 id="account-deletion-heading">{complete ? "Your account has been deleted." : "Your account is being deleted."}</h1>
          <p>{complete ? "Your account deletion is complete." : "Your account is disabled. Your journals, recordings, and other account data are being permanently removed in the background."}</p>
          {!complete && <p>You can safely close this page. You don’t need to stay here for deletion to finish.</p>}
          <button type="button" className="login-google-button account-deletion-return" disabled={busy} onClick={onReturn}>Back to sign in</button>
          {error && <p role="alert">Unable to end this browser session. Please try again.</p>}
        </section>
      </main>
    </div>
  );
}
