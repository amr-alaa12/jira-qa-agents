import { motion } from "motion/react";
import { Component, useId, useState } from "react";
import { download, TRACKS } from "./format.js";
import { tokens } from "./python.js";

export function Button({ variant = "secondary", busy, children, disabled, className = "", ...rest }) {
  const look = {
    primary: "bg-action text-action-ink hover:bg-action-dark",
    secondary: "border border-line bg-surface text-ink hover:border-muted",
    danger: "border border-bad/40 bg-surface text-bad hover:bg-bad-soft",
    good: "bg-[#23733a] text-white hover:bg-[#1a5a2c]",
  }[variant];
  return (
    <button
      type="button"
      disabled={disabled || Boolean(busy)}
      className={`press inline-flex min-h-10 items-center justify-center gap-2 rounded-md px-4 text-[15px] font-semibold disabled:cursor-not-allowed disabled:opacity-55 ${look} ${className}`}
      {...rest}
    >
      {busy ? (
        <>
          <Spinner />
          {busy}
        </>
      ) : (
        children
      )}
    </button>
  );
}

const Spinner = () => (
  <svg aria-hidden="true" viewBox="0 0 16 16" className="size-4 animate-spin">
    <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="2" opacity=".3" />
    <path d="M8 2a6 6 0 0 1 6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
  </svg>
);

export function Field({ label, hint, children }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">
        {label}
      </label>
      {children({ id, className: "control", "aria-describedby": hint ? `${id}-hint` : undefined })}
      {hint && (
        <p id={`${id}-hint`} className="mt-1 max-w-prose text-sm text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

/** The signatures that both sides must share. One line, or several for a class. */
export const Interface = ({ value, onChange }) => (
  <Field
    label="Interface in solution.py"
    hint="The names of the function or class to write, one per line. The code and the tests are written separately, so both need the same names."
  >
    {(props) => (
      <textarea
        {...props}
        className={`${props.className} field-sizing-content min-h-11 max-h-80 resize-y font-mono`}
        rows={Math.min(12, value.split("\n").length)}
        maxLength={2000}
        spellCheck={false}
        placeholder="def shipping_fee(weight_kg):"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    )}
  </Field>
);

/** Keeps the rest of the page alive when one part cannot show what the backend sent. */
export class Guard extends Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidUpdate(old) {
    if (this.state.error && old.name !== this.props.name) this.setState({ error: null });
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="space-y-3 p-4">
        <Notice tone="bad">
          This part of the page cannot be shown. The rest still works. Details: {this.state.error.message}
        </Notice>
        <Button onClick={() => this.setState({ error: null })}>Try again</Button>
      </div>
    );
  }
}

export function Notice({ tone = "info", children }) {
  const look = {
    info: "bg-surface text-muted border border-line",
    good: "bg-good-soft text-good",
    warn: "bg-warn-soft text-warn",
    bad: "bg-bad-soft text-bad",
  }[tone];
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`arrive rounded-md px-4 py-3 ${look}`}>
      {children}
    </div>
  );
}

export const Problem = ({ error }) => (error ? <Notice tone="bad">{error.message}</Notice> : null);

/** Grey lines in the place of the text that is on its way. */
export const Loading = ({ children = "Loading" }) => (
  <div role="status" className="space-y-3 py-4">
    <span className="sr-only">{children}…</span>
    {["w-2/5", "w-4/5", "w-3/5"].map((width) => (
      <div key={width} className={`skeleton h-4 rounded ${width}`} />
    ))}
  </div>
);

export function Tabs({ label, options, value, onChange }) {
  const id = useId();
  return (
    <div role="group" aria-label={label} className="flex gap-6 overflow-x-auto border-b border-line">
      {Object.entries(options).map(([key, name]) => (
        <button
          key={key}
          type="button"
          aria-pressed={key === value}
          onClick={() => onChange(key)}
          className={`relative shrink-0 py-3 text-[15px] font-semibold transition-colors duration-150 ${
            key === value ? "text-ink" : "text-muted hover:text-ink"
          }`}
        >
          {name}
          {key === value && (
            <motion.span
              layoutId={id}
              layoutDependency={value}
              transition={{ duration: 0.22, ease: [0.77, 0, 0.175, 1] }}
              className="absolute inset-x-0 bottom-0 h-[3px] rounded-t-full bg-ink"
            />
          )}
        </button>
      ))}
    </div>
  );
}

/** A choice inside a tab. The options wrap, so all of them stay in view on a phone. */
export const Choices = ({ label, options, value, onChange }) => (
  <div role="group" aria-label={label} className="flex flex-wrap gap-2">
    {Object.entries(options).map(([key, name]) => (
      <button
        key={key}
        type="button"
        aria-pressed={key === value}
        onClick={() => onChange(key)}
        className={`min-h-10 rounded-full border px-4 text-[15px] font-semibold transition-colors duration-150 ${
          key === value ? "border-ink bg-ink text-canvas" : "border-line bg-surface text-muted hover:text-ink"
        }`}
      >
        {name}
      </button>
    ))}
  </div>
);

/** [kind, text] pairs, split into lines. */
function lines(pairs) {
  const found = [[]];
  for (const [kind, text] of pairs) {
    text.split("\n").forEach((part, index) => {
      if (index) found.push([]);
      if (part) found.at(-1).push([kind, part]);
    });
  }
  return found;
}

const INKS = {
  keyword: "text-[#7dbbff]",
  string: "text-[#8fdc9f]",
  number: "text-[#ffe14d]",
  comment: "text-[#93a3c2]",
};

// A log can have 5 MB, which is far too much to colour and to draw.
const SHOWN = { lines: 2000, characters: 200_000 };
function start(content) {
  if (content.length <= SHOWN.characters && content.split("\n", SHOWN.lines + 1).length <= SHOWN.lines) return content;
  return content.slice(0, SHOWN.characters).split("\n").slice(0, SHOWN.lines).join("\n");
}

export function CodeBlock({ name, content, fresh = false }) {
  const shown = start(content);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  const small = "press rounded px-2.5 py-1.5 text-sm font-semibold text-white hover:bg-white/10";
  return (
    <figure className="on-navy overflow-hidden rounded-xl bg-navy">
      <figcaption className="flex items-center gap-1 border-b border-navy-line py-1.5 pr-2 pl-4">
        <span className="mr-auto truncate font-mono text-sm text-navy-muted">{name}</span>
        <button type="button" className={small} onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
        <button type="button" className={small} onClick={() => download(name, content)}>
          Download
        </button>
      </figcaption>
      <pre tabIndex={0} className="max-h-[32rem] overflow-auto p-4 font-mono text-[13px]/6 text-[#e8eefa]">
        <code className={fresh ? "written" : undefined}>
          {lines(name.endsWith(".py") ? tokens(shown) : [[null, shown]]).map((line, index) => (
            <span key={index} style={{ "--line": Math.min(index, 24) }}>
              {line.map(([kind, text], part) => (
                <span key={part} className={INKS[kind]}>
                  {text}
                </span>
              ))}
              {"\n"}
            </span>
          ))}
        </code>
      </pre>
      {shown.length < content.length && (
        <p className="border-t border-navy-line px-4 py-2.5 text-sm text-navy-muted">
          This file is long, so only its start is shown. Download it to read all of it.
        </p>
      )}
    </figure>
  );
}

export function Table({ head, rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[15px]">
        <thead>
          <tr className="border-b border-line text-sm text-muted">
            {head.map((name) => (
              <th key={name} className="py-2 pr-4 font-semibold">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b border-line align-top last:border-0">
              {row.map((cell, column) => (
                <td key={column} className="py-2.5 pr-4 whitespace-pre-line">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const Chevron = () => (
  <svg aria-hidden="true" viewBox="0 0 16 16" className="chevron size-4 shrink-0 text-muted">
    <path d="M6 3.5 10.5 8 6 12.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/** One row that opens to show more. */
export const Fold = ({ summary, children }) => (
  <details className="fold">
    <summary className="flex items-center gap-3 px-4 py-3 transition-colors duration-150 hover:bg-canvas/60">
      <Chevron />
      {summary}
    </summary>
    <div className="px-4 pt-1 pb-5 sm:pl-11">{children}</div>
  </details>
);

export const Rows = ({ as: Tag = "div", children }) => (
  <Tag className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
    {children}
  </Tag>
);

/** Shows which track something belongs to, in words and in its colour. */
export const TrackName = ({ track, children }) => (
  <span className="inline-flex items-center gap-2 whitespace-nowrap">
    <span
      aria-hidden="true"
      className={`h-1 w-4 rounded-full ${{ tests: "bg-tests", code: "bg-code" }[track] ?? "bg-muted"}`}
    />
    {children ?? TRACKS[track]?.label ?? track}
  </span>
);
