import { useCallback, useEffect, useRef, useState } from "react";

/** Loads data when `deps` change. An answer that arrives too late is ignored. */
export function useLoad(load, deps) {
  const [state, setState] = useState({ loading: true });
  const latest = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const reload = useCallback(async () => {
    const request = ++latest.current;
    try {
      const data = await load();
      if (request === latest.current) setState({ data });
    } catch (error) {
      if (request === latest.current) setState((old) => ({ data: old.data, error }));
    }
  }, deps);
  useEffect(() => {
    setState({ loading: true });
    reload();
    return () => {
      latest.current++;
    };
  }, [reload]);
  return { ...state, reload };
}

/**
 * Calls `reload` again and again while the page is visible, and at once when somebody comes back to it.
 * The next call waits for the answer to the last one, so a slow backend is not asked twice.
 */
export function useRefresh(reload, ms) {
  useEffect(() => {
    if (!ms) return;
    let timer;
    let stopped = false;
    let asking = false;
    const ask = async () => {
      clearTimeout(timer);
      if (asking || stopped) return;
      if (!document.hidden) {
        asking = true;
        await reload();
        asking = false;
      }
      if (!stopped) timer = setTimeout(ask, ms);
    };
    const back = () => !document.hidden && ask();
    timer = setTimeout(ask, ms);
    document.addEventListener("visibilitychange", back);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [reload, ms]);
}

/** Runs one action at a time and keeps its error for the page to show. */
export function useAction() {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const act = async (name, action) => {
    setBusy(name);
    setError(null);
    try {
      return await action();
    } catch (problem) {
      setError(problem);
    } finally {
      setBusy(null);
    }
  };
  return { busy, error, act, setError };
}
