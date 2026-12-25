import { motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, isDemo } from "./api.js";
import Commands from "./Commands.jsx";
import Guide, { DemoSignIn } from "./Guide.jsx";
import Landing, { Brand } from "./Landing.jsx";
import Settings from "./Settings.jsx";
import Stories, { SECTIONS } from "./Stories.jsx";
import { useRefresh } from "./hooks.js";
import { useTheme } from "./theme.js";
import { Button, Guard, Loading, Problem } from "./ui.jsx";

const params = () => Object.fromEntries(new URLSearchParams(window.location.search));
const isApple = /Mac|iPhone|iPad/.test(navigator.platform);

export default function App() {
  const [user, setUser] = useState(undefined); // undefined: not known yet, null: signed out
  const [error, setError] = useState(null);

  const signedIn = useRef(false);
  signedIn.current = Boolean(user);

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
    const signedOut = ({ detail }) => {
      if (signedIn.current) setError(new Error(`You were signed out, so sign in again. ${detail?.message ?? ""}`));
      setUser(null);
    };
    window.addEventListener("signed-out", signedOut);
    return () => window.removeEventListener("signed-out", signedOut);
  }, []);

  // An administrator can change this person's role while the page is open.
  const again = useCallback(async () => {
    try {
      setUser(await api.me());
    } catch {
      // Signed out: the event above handles it. No connection: the next action says so.
    }
  }, []);
  useRefresh(again, user && !isDemo ? 5 * 60_000 : undefined);

  const logout = async () => {
    try {
      await api.logout();
      setError(null);
      setUser(null);
    } catch (problem) {
      setError(problem);
    }
  };

  // Without an answer about who this is, the first page still explains the app and opens the demo.
  if ((user === null && !isDemo) || (!user && error)) return <Landing problem={error} onRetry={load} />;
  return <Workspace user={user} error={error} onRetry={load} logout={logout} />;
}

function Workspace({ user, error, onRetry, logout }) {
  // The address holds what is open, because a comment in Jira links to one run.
  const [place, setPlace] = useState(params);
  useEffect(() => {
    const back = () => setPlace(params());
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  const [stories, setStories] = useState([]);
  const [menu, setMenu] = useState(false);
  const [theme, toggleTheme] = useTheme();
  const pages = user?.role === "admin" ? [["stories", "Stories"], ["settings", "Settings"]] : [];
  const page = pages.some(([key]) => key === place.page) ? place.page : "stories";

  const go = (next) => {
    const clean = Object.fromEntries(
      Object.entries({ ...next, demo: isDemo && 1 }).filter(([, value]) => value),
    );
    const address = `/?${new URLSearchParams(clean)}`;
    if (address !== window.location.pathname + window.location.search) window.history.pushState(null, "", address);
    setPlace(clean);
  };
  const setPage = (key) => go({ ...place, page: key === "stories" ? undefined : key });

  const commands = useMemo(() => {
    const open = (key, section) => go({ site: place.site, story: key, section });
    const current = stories.find((story) => story.key === place.story) ?? stories[0];
    return [
      ...stories.map((story) => ({
        id: story.key,
        name: story.title || "Untitled story",
        hint: story.key,
        run: () => open(story.key, place.section),
      })),
      ...(current
        ? Object.entries(SECTIONS).map(([key, name]) => ({
            id: key,
            name: `Open ${name}`,
            hint: current.key,
            run: () => open(current.key, key),
          }))
        : []),
      ...pages.map(([key, name]) => ({ id: `page-${key}`, name, hint: "Page", run: () => setPage(key) })),
      {
        id: "theme",
        name: theme === "dark" ? "Use the light theme" : "Use the dark theme",
        hint: "Appearance",
        run: () => toggleTheme(),
      },
    ];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stories, place, theme, user]);

  return (
    <div className="flex min-h-dvh flex-col">
      {isDemo && (
        <p className="bg-yellow px-4 py-2 text-center text-[15px] font-medium text-navy">
          This is a demo with sample data. Nothing here comes from Jira or from a model.{" "}
          <a href="/?demo=1" className="font-bold underline underline-offset-2">
            Start again
          </a>{" "}
          <a href="/" className="ml-2 font-bold underline underline-offset-2">
            Leave the demo
          </a>
        </p>
      )}
      <header className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b border-line bg-surface px-4 py-2.5 sm:px-6">
        <Brand />
        {pages.length > 0 && (
          <nav aria-label="Pages" className="flex gap-1 max-sm:order-last max-sm:w-full">
            {pages.map(([key, name]) => (
              <button
                key={key}
                type="button"
                aria-current={page === key ? "page" : undefined}
                onClick={() => setPage(key)}
                className="relative min-h-10 rounded-full px-4 font-semibold text-muted transition-colors duration-150 hover:text-ink aria-[current]:text-ink"
              >
                {page === key && (
                  <motion.span
                    layoutId="page"
                    transition={{ duration: 0.22, ease: [0.77, 0, 0.175, 1] }}
                    className="absolute inset-0 rounded-full bg-canvas"
                  />
                )}
                <span className="relative">{name}</span>
              </button>
            ))}
          </nav>
        )}
        <div className="ml-auto flex min-w-0 items-center gap-1">
          {user && (
            <button
              type="button"
              onClick={() => setMenu(true)}
              className="press mr-1 hidden min-h-10 items-center gap-6 rounded-full border border-line pr-2 pl-4 text-[15px] text-muted hover:border-muted lg:flex"
            >
              Go to…
              <kbd className="rounded-full bg-canvas px-2.5 py-1 font-sans text-[13px] font-semibold">
                {isApple ? "⌘K" : "Ctrl K"}
              </kbd>
            </button>
          )}
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={theme === "dark" ? "Use the light theme" : "Use the dark theme"}
            className="press grid size-10 shrink-0 place-items-center rounded-full hover:bg-canvas"
          >
            <ThemeIcon dark={theme === "dark"} />
          </button>
          {user && (
            <>
              <span className="hidden truncate px-2 text-[15px] text-muted sm:block">{user.name}</span>
              <button
                type="button"
                onClick={logout}
                className="press min-h-10 shrink-0 rounded-full px-3 font-semibold hover:bg-canvas"
              >
                Sign out
              </button>
            </>
          )}
        </div>
      </header>
      {error && (
        <div className="space-y-3 p-4 sm:p-6">
          <Problem error={error} />
          <Button onClick={onRetry}>Try again</Button>
        </div>
      )}
      {isDemo && user === null && (
        <DemoSignIn
          onSignIn={() => {
            api.signIn();
            onRetry();
          }}
        />
      )}
      {user === undefined && !error && (
        <div className="max-w-2xl px-6 py-4">
          <Loading />
        </div>
      )}
      {user && (
        <Guard name={page}>
          {page === "settings" ? (
            <Settings user={user} />
          ) : (
            <Stories user={user} place={place} go={go} onStories={setStories} />
          )}
        </Guard>
      )}
      {user && <Commands commands={commands} open={menu} setOpen={setMenu} />}
      {isDemo && <Guide {...{ user, page, stories, place, go, setPage }} />}
    </div>
  );
}

/** A sun whose disc is covered by the moon's shadow in the dark theme. */
const ThemeIcon = ({ dark }) => (
  <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5">
    <mask id="moon">
      <rect width="24" height="24" fill="#fff" />
      <circle
        r="7"
        cx="17"
        cy="7"
        fill="#000"
        style={{ transform: dark ? "none" : "translate(12px, -12px)", transition: "transform 400ms var(--ease-out)" }}
      />
    </mask>
    <circle
      cx="12"
      cy="12"
      r="9"
      fill="currentColor"
      mask="url(#moon)"
      style={{ transform: dark ? "none" : "scale(0.6)", transformOrigin: "center", transition: "transform 400ms var(--ease-out)" }}
    />
    <g
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      style={{ opacity: dark ? 0 : 1, transition: "opacity 250ms ease" }}
    >
      {Array.from({ length: 8 }, (_, index) => (
        <path key={index} d="M12 1.5v2" transform={`rotate(${index * 45} 12 12)`} />
      ))}
    </g>
  </svg>
);
