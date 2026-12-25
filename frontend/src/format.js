export const TRACKS = {
  code: { label: "Code", file: "solution.py" },
  tests: { label: "Tests", file: "test_solution.py" },
};

const date = (value) => new Date(/(Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`);
/** True if `value` is less than `minutes` ago. */
export const isRecent = (value, minutes) => Boolean(value) && Date.now() - date(value) < minutes * 60_000;

/** The backend saves times in UTC; people read them in their own time zone. */
export function time(value) {
  if (!value) return "";
  return date(value).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

/** Only the time of the day, with seconds. */
export const clock = (value) => (value ? date(value).toLocaleTimeString("en-GB") : "");

export function download(name, content, type = "text/plain") {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** "needs_review" -> "Needs review". For a value that this version of the page does not know yet. */
export const words = (value) => {
  const text = String(value ?? "").replaceAll("_", " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
};
export const trackName = (track) => TRACKS[track]?.label ?? words(track);
