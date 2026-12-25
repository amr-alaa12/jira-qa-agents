import { useEffect, useState } from "react";
import { flushSync } from "react-dom";

const KEY = "theme";
const saved = () => {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null; // storage can be blocked; the system's theme is used then
  }
};
const system = () => (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");

export const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function useMedia(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const change = () => setMatches(media.matches);
    change();
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, [query]);
  return matches;
}

/** The theme of the app, and a switch that spreads the new one from the button that was pressed. */
export function useTheme() {
  const [theme, setTheme] = useState(() => saved() ?? system());
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    return () => {
      delete document.documentElement.dataset.theme;
    };
  }, [theme]);

  const toggle = (event) => {
    const next = theme === "dark" ? "light" : "dark";
    const apply = () => {
      document.documentElement.dataset.theme = next;
      flushSync(() => setTheme(next));
    };
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // The choice then lasts until the page is closed.
    }
    if (!document.startViewTransition || calm()) return apply();
    const box = event?.currentTarget?.getBoundingClientRect?.();
    const x = box ? box.left + box.width / 2 : window.innerWidth / 2;
    const y = box ? box.top + box.height / 2 : 0;
    const reach = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
    document.documentElement.classList.add("theme-change");
    const change = document.startViewTransition(apply);
    change.ready
      .then(() =>
        document.documentElement.animate(
          { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
          { duration: 520, easing: "cubic-bezier(0.77, 0, 0.175, 1)", pseudoElement: "::view-transition-new(root)" },
        ),
      )
      .catch(() => {}); // skipped, for example in a hidden tab: the theme has changed all the same
    change.finished.finally(() => document.documentElement.classList.remove("theme-change"));
  };
  return [theme, toggle];
}
