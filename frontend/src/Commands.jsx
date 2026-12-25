import { useEffect, useRef, useState } from "react";

/** The quick menu (Ctrl+K). It opens without an animation, because it is used all day. */
export default function Commands({ commands, open, setOpen }) {
  const dialog = useRef(null);
  const [text, setText] = useState("");
  const [index, setIndex] = useState(0);
  useEffect(() => {
    const press = (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((old) => !old);
      }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [setOpen]);
  useEffect(() => {
    if (open) {
      setText("");
      setIndex(0);
      dialog.current.showModal();
    } else dialog.current.close();
  }, [open]);

  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = commands.filter(({ name, hint = "" }) =>
    words.every((word) => `${name} ${hint}`.toLowerCase().includes(word)),
  );
  const found = matches.slice(0, 50); // a project can have hundreds of stories
  const at = Math.min(index, found.length - 1);
  const run = (command) => {
    setOpen(false);
    command?.run();
  };
  const press = (event) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step && found.length) {
      event.preventDefault();
      setIndex((at + step + found.length) % found.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      run(found[at]);
    }
  };
  useEffect(() => {
    dialog.current.querySelector("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  }, [at]);

  return (
    <dialog
      ref={dialog}
      aria-label="Quick menu"
      onClose={() => setOpen(false)}
      onClick={(event) => event.target === dialog.current && setOpen(false)}
      className="mx-auto mt-[14vh] w-[min(38rem,calc(100vw-2rem))] overflow-hidden rounded-2xl border border-line bg-surface p-0 text-ink shadow-[0_24px_80px_rgb(10_20_45/0.35)] backdrop:bg-navy/40"
    >
      <input
        role="combobox"
        aria-expanded="true"
        aria-controls="commands"
        aria-activedescendant={found.length ? `command-${at}` : undefined}
        aria-label="Go to a story or a page"
        placeholder="Go to a story or a page"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setIndex(0);
        }}
        onKeyDown={press}
        className="w-full border-b border-line bg-transparent px-5 py-4 text-lg outline-none placeholder:text-muted"
      />
      <ul id="commands" role="listbox" aria-label="Results" className="max-h-[22rem] overflow-y-auto p-2">
        {found.map((command, place) => (
          <li
            key={command.id}
            id={`command-${place}`}
            role="option"
            aria-selected={place === at}
            onPointerMove={() => setIndex(place)}
            onClick={() => run(command)}
            className="flex cursor-pointer items-baseline justify-between gap-4 rounded-lg px-3 py-2.5 aria-selected:bg-canvas"
          >
            <span className="min-w-0 truncate font-medium">{command.name}</span>
            <span className="shrink-0 text-sm text-muted">{command.hint}</span>
          </li>
        ))}
        {matches.length > found.length && (
          <li className="px-3 py-2 text-sm text-muted">Type more to find the other {matches.length - found.length}.</li>
        )}
        {!found.length && <li className="px-3 py-6 text-muted">Nothing matches “{text}”.</li>}
      </ul>
    </dialog>
  );
}
