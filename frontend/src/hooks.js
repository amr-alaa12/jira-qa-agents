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
