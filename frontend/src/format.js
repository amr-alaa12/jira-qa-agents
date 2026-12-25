export const TRACKS = {
  code: { label: "Code", file: "solution.py" },
  tests: { label: "Tests", file: "test_solution.py" },
};

/** The backend saves times in UTC; people read them in their own time zone. */
export function time(value) {
  const utc = /(Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`;
  return new Date(utc).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function download(name, content, type = "text/plain") {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
