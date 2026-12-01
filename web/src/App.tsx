import { toast } from "sonner";
import { ERROR_TOAST, Toaster } from "@/components/ui/sonner";
import { FormEvent, ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Building2, ChartColumn, LayoutDashboard, Eye, FileText, LogOut, Search, Settings as SettingsIcon, Target, UserRound } from "lucide-react";

import { Companies } from "./Companies";
import { Dashboard } from "./Dashboard";
import { Drafts } from "./Drafts";
import { Evaluation } from "./Evaluation";
import { Icps } from "./Icps";
import { Profile } from "./Profile";
import { Searches } from "./Searches";
import { Watchlists } from "./Watchlists";
import { Settings } from "./Settings";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { stagger } from "./motion";
import { Field, ScoreBar } from "./ui";

type User = { id: number; email: string };

function Wordmark() {
  return <span className="font-display text-2xl tracking-[var(--tracking-display)]">ScoutAI</span>;
}

/** Static, decorative mock of Scout's own ICP list, shown beside the auth form. */
function AppPreview() {
  const rows = [
    { name: "DACH fintech", fit: 60, timing: 40, signals: ["hiring", "funding"] },
    { name: "US devtools", fit: 50, timing: 50, signals: ["launch"] },
    { name: "Nordic retail", fit: 70, timing: 30, signals: ["expansion"] },
  ];
  return (
    <div
      aria-hidden="true"
      style={stagger(2)}
      className="crop rise ml-auto flex h-[420px] w-full max-w-xl overflow-hidden rounded-[3px] bg-surface shadow-[var(--shadow-sheet)]"
    >
      <div className="w-40 shrink-0 border-r border-line p-4 text-sm">
        <div className="mb-5 font-display text-lg">ScoutAI</div>
        <div className="mb-1 flex items-center gap-2 rounded-field px-2 py-1.5 text-ink-soft">
          <UserRound size={14} /> Profile
        </div>
        <div className="flex items-center gap-2 rounded-field bg-warm px-2 py-1.5 font-medium">
          <Target size={14} /> ICPs
        </div>
      </div>
      <div className="flex-1 bg-surface p-5">
        <div className="mb-4 font-display text-xl">Ideal customer profiles</div>
        <div className="set flex flex-col">
          {rows.map((r, i) => (
            <div key={r.name} className="rise py-3 text-sm" style={stagger(i + 3)}>
              <div className="mb-2 font-medium">{r.name}</div>
              <ScoreBar value={r.fit} index={i + 4} className="mb-2 h-1.5" />
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="secondary">fit {r.fit}</Badge>
                <Badge variant="secondary">timing {r.timing}</Badge>
                {r.signals.map((s) => (
                  <span key={s} className="rounded-[2px] border border-line px-2 py-0.5 text-xs">
                    {s}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Login({ onAuthenticated }: { onAuthenticated: (user: User) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(false);
  const label = mode === "login" ? "Log in" : "Sign up";

  async function submit(e: FormEvent) {
    e.preventDefault();
    const r = await fetch(`/api/v1/auth/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, remember_me: rememberMe }),
    });
    const body = await r.json().catch(() => null);
    if (r.ok) return onAuthenticated(body as User);
    toast.error(typeof body?.detail === "string" ? body.detail : "Check your email and password (8+ characters)", ERROR_TOAST);
  }

  return (
    <main className="grid min-h-screen md:grid-cols-2">
      <div className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <div className="rise mb-10 text-center">
            <Wordmark />
          </div>
          <h1 className="rise mb-8 text-center text-5xl" style={stagger(1)}>{label}</h1>
          <form onSubmit={submit} className="rise flex flex-col gap-4" style={stagger(2)}>
            <Field label="Email">
              <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Password">
              <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            <Label className="gap-2 font-normal text-ink-soft">
              <Checkbox checked={rememberMe} onCheckedChange={(c) => setRememberMe(c === true)} />
              Remember me
            </Label>
            <Button type="submit" className="crop h-12">
              {label}
            </Button>
          </form>
          <Button
            variant="outline"
            className="rise mt-3 h-12 w-full"
            style={stagger(3)}
            onClick={() => setMode(mode === "login" ? "signup" : "login")}
          >
            {mode === "login" ? "Sign up instead" : "Back to login"}
          </Button>
        </div>
      </div>
      <div className="proof-solid hidden items-center overflow-hidden border-l border-line md:flex">
        <div className="w-full pl-12">
          <AppPreview />
          <p style={stagger(5)} className="rise mt-10 max-w-md font-display text-2xl leading-tight tracking-[var(--tracking-display)]">
            Find companies that match your ideal customer, with outreach that only uses facts it can prove.
          </p>
        </div>
      </div>
    </main>
  );
}

type Section = "dashboard" | "profile" | "icps" | "searches" | "companies" | "watchlists" | "drafts" | "evaluation" | "settings";

const NAV: { id: Section; label: string; icon: typeof UserRound }[] = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "profile", label: "Profile", icon: UserRound },
  { id: "icps", label: "ICPs", icon: Target },
  { id: "searches", label: "Search", icon: Search },
  { id: "companies", label: "Companies", icon: Building2 },
  { id: "watchlists", label: "Watchlists", icon: Eye },
  { id: "drafts", label: "Drafts", icon: FileText },
  { id: "evaluation", label: "Evaluation", icon: ChartColumn },
  { id: "settings", label: "Settings", icon: SettingsIcon },
];

// Pages that hold in-progress work (a researched Company, a typed domain, a half-edited form, a
// running Search) stay mounted once visited, hidden while another tab is showing. The other pages
// are lists of saved data; they remount and reload when shown, so they are never stale.
const KEEP_ALIVE: ReadonlySet<Section> = new Set(["profile", "icps", "searches", "companies", "watchlists"]);

function Home({ user, onUnauthorized }: { user: User; onUnauthorized: () => void }) {
  // Digest emails link to /?company=<id>: open that Company.
  const linked = Number(new URLSearchParams(window.location.search).get("company"));
  // HubSpot's OAuth redirect lands on /?hubspot=...: show Settings, where the result is reported.
  const backFromHubSpot = new URLSearchParams(window.location.search).has("hubspot");
  const [section, setSection] = useState<Section>(
    linked > 0 ? "companies" : backFromHubSpot ? "settings" : "dashboard",
  );
  const [visited, setVisited] = useState<ReadonlySet<Section>>(() => new Set([section]));
  const [openCompanyId, setOpenCompanyId] = useState<number | undefined>(linked > 0 ? linked : undefined);
  // Bumped on every open, so opening the same Company again still reloads it.
  const [openRequest, setOpenRequest] = useState(0);

  // The active-nav indicator slides to the current item (transform only). jsdom has no layout, so it measures 0 there.
  const navRef = useRef<HTMLElement>(null);
  const [indicator, setIndicator] = useState<{ y: number; h: number } | null>(null);
  useLayoutEffect(() => {
    const active = navRef.current?.querySelector<HTMLElement>('[aria-current="page"]');
    if (active) setIndicator({ y: active.offsetTop, h: active.offsetHeight });
  }, [section]);

  const go = (next: Section) => {
    setSection(next);
    setVisited((v) => (v.has(next) ? v : new Set(v).add(next)));
  };
  const openCompany = (id: number) => {
    setOpenCompanyId(id);
    setOpenRequest((n) => n + 1);
    go("companies");
  };

  const pages: Record<Section, ReactNode> = {
    dashboard: <Dashboard onOpenCompany={openCompany} />,
    profile: <Profile />,
    icps: <Icps />,
    searches: <Searches onOpenCompany={openCompany} />,
    companies: <Companies openId={openCompanyId} openRequest={openRequest} />,
    watchlists: <Watchlists onOpenCompany={openCompany} />,
    drafts: <Drafts />,
    evaluation: <Evaluation />,
    settings: <Settings />,
  };

  useEffect(() => {
    fetch("/api/v1/health")
      .then((r) => {
        if (r.status === 401) {
          onUnauthorized();
          return null;
        }
        return r.ok ? r.json() : Promise.reject(new Error(String(r.status)));
      })
      .catch(() => toast.error("Could not reach the API", ERROR_TOAST));
  }, [onUnauthorized]);

  async function logout() {
    await fetch("/api/v1/auth/logout", { method: "POST" });
    onUnauthorized();
  }

  return (
    <div className="flex min-h-screen">
      <aside className="relative flex w-60 shrink-0 flex-col border-r border-line bg-paper px-3 py-5">
        <div aria-hidden="true" className="proof pointer-events-none absolute inset-0" />
        <div className="relative mb-6 px-3">
          <Wordmark />
        </div>
        <nav ref={navRef} aria-label="Main" className="relative flex flex-col gap-0.5">
          {indicator && (
            <div
              aria-hidden="true"
              className="nav-ind"
              data-ready={indicator.h > 0 ? true : undefined}
              style={{ height: indicator.h, transform: `translateY(${indicator.y}px)` }}
            />
          )}
          {NAV.map(({ id, label, icon: Icon }) => (
            <Button
              key={id}
              variant="ghost"
              aria-current={section === id ? "page" : undefined}
              onClick={() => go(id)}
              className={`relative h-auto justify-start gap-2.5 rounded-[2px] border-transparent border-l-2 px-3 py-2 ${
                section === id
                  ? "bg-transparent font-medium text-ink hover:bg-transparent"
                  : "text-ink-soft hover:bg-paper-hi/70 hover:text-ink"
              }`}
            >
              <Icon size={16} strokeWidth={1.75} />
              {label}
            </Button>
          ))}
        </nav>
        <div className="relative mt-auto flex flex-col gap-3 px-3">
          <p className="truncate text-xs text-ink-soft" title={user.email}>
            {user.email}
          </p>
          <Button variant="outline" className="h-9 self-start" onClick={logout}>
            <LogOut size={14} /> Log out
          </Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 bg-paper px-10 py-8">
        <div className="max-w-3xl">
          {NAV.map(({ id }) =>
            KEEP_ALIVE.has(id) ? (
              visited.has(id) && (
                <div key={id} hidden={id !== section} className="page-in">
                  {pages[id]}
                </div>
              )
            ) : (
              id === section && <div key={id} className="page-in">
                {pages[id]}
              </div>
            ),
          )}
        </div>
      </main>
    </div>
  );
}

function AppShell() {
  // undefined = still checking, null = not logged in
  const [user, setUser] = useState<User | null | undefined>(undefined);

  const loggedOut = useCallback(() => setUser(null), []);

  useEffect(() => {
    fetch("/api/v1/auth/session")
      .then((r) => (r.ok ? (r.json() as Promise<User>) : null))
      .then(setUser)
      .catch(() => setUser(null));
  }, []);

  if (user === undefined)
    return (
      <main role="status" className="fade-in grid min-h-screen place-items-center">
        <span className="visually-hidden">Loading…</span>
        <span aria-hidden="true" className="font-display text-2xl tracking-[var(--tracking-display)] text-ink-soft">
          ScoutAI
        </span>
      </main>
    );
  if (user === null) return <Login onAuthenticated={setUser} />;
  return <Home user={user} onUnauthorized={loggedOut} />;
}

export function App() {
  return (
    <>
      <AppShell />
      <Toaster />
    </>
  );
}
