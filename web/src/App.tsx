import { FormEvent, useCallback, useEffect, useState } from "react";

import { Icps } from "./Icps";
import { Profile } from "./Profile";

type User ={ id: number; email: string };

const shell = { fontFamily: "system-ui", padding: "2rem" } as const;

function Login({ onAuthenticated }: { onAuthenticated: (user: User) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const label = mode === "login" ? "Log in" : "Sign up";

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const r = await fetch(`/api/v1/auth/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, remember_me: rememberMe }),
    });
    const body = await r.json().catch(() => null);
    if (r.ok) return onAuthenticated(body as User);
    setError(typeof body?.detail === "string" ? body.detail : "Check your email and password (8+ characters)");
  }

  return (
    <main style={shell}>
      <h1>{label}</h1>
      <form onSubmit={submit}>
        <p>
          <label>
            Email <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
        </p>
        <p>
          <label>
            Password{" "}
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
        </p>
        <p>
          <label>
            <input
              type="checkbox"
              checked={rememberMe}
              onChange={(e) => setRememberMe(e.target.checked)}
            />{" "}
            Remember me
          </label>
        </p>
        {error && <p role="alert">{error}</p>}
        <button type="submit">{label}</button>
      </form>
      <p>
        <button type="button" onClick={() => setMode(mode === "login" ? "signup" : "login")}>
          {mode === "login" ? "Sign up instead" : "Back to login"}
        </button>
      </p>
    </main>
  );
}

function Home({ user, onUnauthorized }: { user: User; onUnauthorized: () => void }) {
  const [status, setStatus] = useState("checking...");

  useEffect(() => {
    fetch("/api/v1/health")
      .then((r) => {
        if (r.status === 401) {
          onUnauthorized();
          return null;
        }
        return r.ok ? r.json() : Promise.reject(new Error(String(r.status)));
      })
      .then((body: { status: string } | null) => body && setStatus(body.status))
      .catch(() => setStatus("unreachable"));
  }, [onUnauthorized]);

  async function logout() {
    await fetch("/api/v1/auth/logout", { method: "POST" });
    onUnauthorized();
  }

  return (
    <main style={shell}>
      <h1>Scout</h1>
      <p>
        {user.email} <button onClick={logout}>Log out</button>
      </p>
      <p>API: {status}</p>
      <Profile />
      <Icps />
    </main>
  );
}

export function App() {
  // undefined = still checking, null = not logged in
  const [user, setUser] = useState<User | null | undefined>(undefined);

  const loggedOut = useCallback(() => setUser(null), []);

  useEffect(() => {
    fetch("/api/v1/auth/session")
      .then((r) => (r.ok ? (r.json() as Promise<User>) : null))
      .then(setUser)
      .catch(() => setUser(null));
  }, []);

  if (user === undefined) return <main style={shell}>Loading...</main>;
  if (user === null) return <Login onAuthenticated={setUser} />;
  return <Home user={user} onUnauthorized={loggedOut} />;
}
