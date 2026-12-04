import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthenticatedCloud, CloudAuthApp } from "../src/cloud/CloudAuthApp";

const auth = vi.hoisted(() => ({
  isLoading: false,
  activeNavigator: undefined as string | undefined,
  isAuthenticated: false,
  error: undefined as Error | undefined,
  signinRedirect: vi.fn(),
  removeUser: vi.fn(),
  user: { profile: { email: "journal@example.com", sub: "test-user" } },
}));
vi.mock("react-oidc-context", () => ({ useAuth: () => auth }));
vi.mock("../src/cloud/CloudIngestApp", () => ({
  CloudIngestApp: ({ onAccountDeleted }: { onAccountDeleted: (complete: boolean) => Promise<void> }) => <div>Your journal workspace <button onClick={() => void onAccountDeleted(false)}>Accept deletion</button></div>,
}));

beforeEach(() => {
  auth.isLoading = false;
  auth.activeNavigator = undefined;
  auth.isAuthenticated = false;
  auth.error = undefined;
  auth.signinRedirect.mockReset();
  auth.removeUser.mockReset().mockResolvedValue(undefined);
  sessionStorage.clear();
});

describe("login home page", () => {
  it("shows the finished login page without the early preview warning", () => {
    render(<AuthenticatedCloud />);
    expect(screen.getByRole("heading", { name: "Your story starts here." })).toBeVisible();
    expect(screen.queryByText(/early preview|fictional recordings|backend authorization testing/i)).not.toBeInTheDocument();
  });

  it("starts Google sign-in and prevents repeated clicks while redirecting", async () => {
    let finish!: () => void;
    auth.signinRedirect.mockImplementation(() => new Promise<void>(resolve => { finish = resolve; }));
    render(<AuthenticatedCloud />);
    const button = screen.getByRole("button", { name: "Continue with Google" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(auth.signinRedirect).toHaveBeenCalledExactlyOnceWith({ extraQueryParams: { identity_provider: "Google" } });
    expect(button).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Opening your space");
    finish();
    await waitFor(() => expect(button).toBeEnabled());
  });

  it("offers a retry after a redirect failure without exposing internal errors", async () => {
    auth.signinRedirect.mockRejectedValue(new Error("internal provider details"));
    render(<AuthenticatedCloud />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Please try again with Google");
    expect(screen.queryByText(/internal provider details/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
  });

  it("disables sign-in during session restoration and provider navigation", () => {
    auth.isLoading = true;
    const { rerender } = render(<AuthenticatedCloud />);
    expect(screen.getByRole("button")).toBeDisabled();
    auth.isLoading = false;
    auth.activeNavigator = "signinRedirect";
    rerender(<AuthenticatedCloud />);
    expect(screen.getByRole("button")).toBeDisabled();
  });

  it("keeps the login available after a provider callback error", () => {
    auth.error = new Error("callback failed");
    render(<AuthenticatedCloud />);
    expect(screen.getByRole("alert")).toHaveTextContent("Please try again");
    expect(screen.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
  });

  it("shows the deletion notice when Cognito rejects a disabled user on callback", async () => {
    const first = render(<AuthenticatedCloud />);
    auth.error = Object.assign(new Error("User is not enabled"), {
      error: "invalid_request", error_description: "User is not enabled",
    });
    first.rerender(<AuthenticatedCloud />);
    expect(await screen.findByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Continue with Google" })).not.toBeInTheDocument();
    expect(screen.queryByText("Your journal workspace")).not.toBeInTheDocument();
    first.unmount();
    auth.error = undefined;
    render(<AuthenticatedCloud />);
    expect(screen.getByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Back to sign in" }));
    expect(await screen.findByRole("button", { name: "Continue with Google" })).toBeVisible();
  });

  it("recognizes the disabled-user message without a structured error description", async () => {
    auth.error = new Error("User is not enabled.");
    render(<AuthenticatedCloud />);
    expect(await screen.findByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
  });

  it("does not interpret unrelated invalid_request errors as account deletion", () => {
    auth.error = Object.assign(new Error("Google Error - 400 invalid_request"), {
      error: "invalid_request", error_description: "Google Error - 400 invalid_request",
    });
    render(<AuthenticatedCloud />);
    expect(screen.getByRole("alert")).toHaveTextContent("Please try again");
    expect(screen.queryByRole("heading", { name: "Your account is being deleted." })).not.toBeInTheDocument();
  });

  it("handles a disabled-user error thrown directly by sign-in", async () => {
    auth.signinRedirect.mockRejectedValue(new Error("User is not enabled"));
    render(<AuthenticatedCloud />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
  });

  it("shows the workspace for an authenticated user", () => {
    auth.isAuthenticated = true;
    render(<AuthenticatedCloud />);
    expect(screen.getByText("Your journal workspace")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Continue with Google" })).not.toBeInTheDocument();
  });

  it("replaces the workspace with the deletion notice and keeps it on reload", async () => {
    auth.isAuthenticated = true;
    const first = render(<AuthenticatedCloud />);
    fireEvent.click(screen.getByRole("button", { name: "Accept deletion" }));
    expect(await screen.findByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
    expect(screen.queryByText("Your journal workspace")).not.toBeInTheDocument();
    expect(auth.removeUser).toHaveBeenCalledOnce();
    first.unmount();
    auth.isAuthenticated = false;
    render(<AuthenticatedCloud />);
    expect(screen.getByRole("heading", { name: "Your account is being deleted." })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Back to sign in" }));
    expect(await screen.findByRole("button", { name: "Continue with Google" })).toBeVisible();
  });

  it("explains missing configuration and prevents an unusable sign-in", () => {
    render(<CloudAuthApp />);
    expect(screen.getByRole("alert")).toHaveTextContent("Sign-in isn’t available right now. Please try again later.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("VITE_COGNITO");
    expect(screen.getByRole("button", { name: "Continue with Google" })).toBeDisabled();
  });

  it("shows the workspace without the old top-right account bar once signed in", () => {
    auth.isAuthenticated = true;
    render(<AuthenticatedCloud />);
    expect(screen.getByText("Your journal workspace")).toBeVisible();
    expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
  });
});
