import { useId, useState } from "react";
import { download } from "./format.js";

const field =
  "w-full rounded-md border border-line bg-white px-3 py-2 text-[15px] text-ink placeholder:text-muted/80";

export function Button({ variant = "secondary", busy, children, disabled, className = "", ...rest }) {
  const look = {
    primary: "bg-accent text-white hover:bg-accent-dark",
    secondary: "border border-line bg-white text-ink hover:bg-canvas",
    danger: "border border-bad/40 bg-white text-bad hover:bg-bad-soft",
  }[variant];
  return (
    <button
      type="button"
      disabled={disabled || Boolean(busy)}
      className={`inline-flex min-h-10 items-center justify-center rounded-md px-4 text-[15px] font-semibold disabled:cursor-not-allowed disabled:opacity-55 ${look} ${className}`}
      {...rest}
    >
      {busy || children}
    </button>
  );
}

export function Field({ label, hint, children }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">
        {label}
      </label>
      {children({ id, className: field, "aria-describedby": hint ? `${id}-hint` : undefined })}
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-sm text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function Notice({ tone = "info", children }) {
  const look = {
    info: "bg-accent-soft text-accent-dark",
    good: "bg-good-soft text-good",
    warn: "bg-warn-soft text-warn",
    bad: "bg-bad-soft text-bad",
  }[tone];
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`rounded-md px-4 py-3 ${look}`}>
      {children}
    </div>
  );
}

export const Problem = ({ error }) => (error ? <Notice tone="bad">{error.message}</Notice> : null);

export const Loading = ({ children = "Loading" }) => (
  <p role="status" className="py-6 text-muted">
    {children}…
  </p>
);

export function Tabs({ label, options, value, onChange }) {
  return (
    <div role="group" aria-label={label} className="flex gap-6 overflow-x-auto border-b border-line">
      {Object.entries(options).map(([key, name]) => (
        <button
          key={key}
          type="button"
          aria-pressed={key === value}
          onClick={() => onChange(key)}
          className={`-mb-px shrink-0 border-b-2 py-2.5 text-[15px] font-semibold ${
            key === value
              ? "border-accent text-accent"
              : "border-transparent text-muted hover:text-ink"
          }`}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

export function CodeBlock({ name, content }) {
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
  const small = "rounded px-2 py-1 text-sm font-semibold text-slate-200 hover:bg-white/10";
  return (
    <figure className="overflow-hidden rounded-md bg-[#1b2532]">
      <figcaption className="flex items-center gap-1 border-b border-white/10 px-3 py-1.5">
        <span className="mr-auto truncate font-mono text-sm text-slate-300">{name}</span>
        <button type="button" className={small} onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
        <button type="button" className={small} onClick={() => download(name, content)}>
          Download
        </button>
      </figcaption>
      <pre tabIndex={0} className="max-h-[32rem] overflow-auto p-4 font-mono text-[13px]/6 text-slate-100">
        {content}
      </pre>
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
                <td key={column} className="py-2 pr-4 whitespace-pre-line">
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
