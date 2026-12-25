import { useEffect, useState } from "react";
import { api } from "./api.js";
import Settings from "./Settings.jsx";
import Stories from "./Stories.jsx";
import { Button, Loading, Notice, Problem } from "./ui.jsx";

const params = () => Object.fromEntries(new URLSearchParams(window.location.search));

export default function App() {
  const [user, setUser] = useState(undefined); // undefined: not known yet, null: signed out
  const [error, setError] = useState(null);
  const [page, setPage] = useState("stories");
  // The address holds what is open, because a comment in Jira links to one run.
  const [place, setPlace] = useState(params);

  const load = async () => {
    setError(null);
    try {
      setUser(await api.me());
    } catch (problem) {
      if (problem.status === 401) setUser(null);
      else setError(problem);
    }
  };
  useEffect(() => {
    load();
    const signedOut = () => setUser(null);
    window.addEventListener("signed-out", signedOut);
    return () => window.removeEventListener("signed-out", signedOut);
  }, []);

  const go = (next) => {
    const clean = Object.fromEntries(Object.entries(next).filter(([, value]) => value));
    window.history.replaceState(null, "", `/?${new URLSearchParams(clean)}`);
    setPlace(clean);
  };
  const logout = async () => {
    try {
      await api.logout();
      setPage("stories");
      setUser(null);
    } catch (problem) {
      setError(problem);
    }
  };

  if (user === null) return <SignIn />;
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-line bg-white px-4 py-2.5 sm:px-6">
        <Brand />
        {user?.role === "admin" && (
          <nav aria-label="Pages" className="flex gap-1">
            {[["stories", "Stories"], ["settings", "Settings"]].map(([key, name]) => (
              <button
                key={key}
                type="button"
                aria-current={page === key ? "page" : undefined}
                onClick={() => setPage(key)}
                className="min-h-10 rounded-md px-3 font-semibold text-muted hover:text-ink aria-[current]:bg-accent-soft aria-[current]:text-accent"
              >
                {name}
              </button>
            ))}
          </nav>
        )}
        {user && (
          <div className="ml-auto flex min-w-0 items-center gap-3">
            <span className="truncate text-[15px] text-muted">{user.name}</span>
            <button type="button" onClick={logout} className="min-h-10 shrink-0 font-semibold text-accent hover:underline">
              Sign out
            </button>
          </div>
        )}
      </header>
      {error && (
        <div className="space-y-3 p-4 sm:p-6">
          <Problem error={error} />
          <Button onClick={load}>Try again</Button>
        </div>
      )}
      {!user && !error && <div className="px-6"><Loading /></div>}
      {user && (page === "settings" ? <Settings user={user} /> : <Stories user={user} place={place} go={go} />)}
    </div>
  );
}

const Brand = () => (
  <span className="flex items-center gap-2.5 text-lg font-bold tracking-tight">
    <img src="/favicon.svg" alt="" className="size-7" />
    Jira QA Agents
  </span>
);

function SignIn() {
  const { origin, search } = window.location;
  return (
    <main className="grid min-h-dvh place-items-center px-5 py-10">
      <div className="w-full max-w-md space-y-6">
        <Brand />
        <h1 className="text-3xl/tight font-bold tracking-tight text-balance">
          Turn a Jira story into code and tests you can check
        </h1>
        <p className="text-muted">
          Import your stories, draft the files, and approve a run only after reading its evidence.
        </p>
        <a
          href={api.loginUrl(search ? `${origin}/${search}` : origin)}
          className="inline-flex min-h-11 items-center rounded-md bg-accent px-5 font-semibold text-white hover:bg-accent-dark"
        >
          Sign in with Atlassian
        </a>
        <Notice>You only see stories that your own Jira account can open.</Notice>
      </div>
    </main>
  );
}
