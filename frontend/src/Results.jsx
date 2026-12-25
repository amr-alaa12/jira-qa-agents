import { trackName as label, words } from "./format.js";
import { Table, TrackName } from "./ui.jsx";

const CATEGORIES = {
  test_case_issue: "Test case issue",
  code_bug: "Code bug",
  flaky: "Flaky",
  environment: "Environment",
};

export const Part = ({ title, children }) => (
  <div>
    <h3 className="mb-1 font-semibold">{title}</h3>
    {children}
  </div>
);

/** What happened in some test runs, in words. */
export function outcome(results) {
  const finished = results.filter((result) => !result.environment_error);
  const passed = finished.filter((result) => result.passed).length;
  const broken = results.length - finished.length;
  return [
    finished.length > 0 && `${passed} of ${finished.length} test runs passed`,
    broken > 0 && `${broken} stopped by the environment`,
    !results.length && "tests not run",
  ]
    .filter(Boolean)
    .join(", ");
}

/** One mark for each test run. */
export const Marks = ({ results }) =>
  results.length > 0 && (
    <span aria-hidden="true" className="ml-3 inline-flex flex-wrap gap-1 align-middle">
      {results.slice(0, 20).map((result) => (
        <span
          key={result.run_number}
          className={`size-3 rounded-[4px] ${result.environment_error ? "border-2 border-muted" : result.passed ? "bg-good" : "bg-bad"}`}
        />
      ))}
    </span>
  );

/** The same failure in several test runs is shown once. */
function distinct(results) {
  const found = new Map();
  for (const result of results) {
    for (const failure of result.failures) {
      const key = JSON.stringify([failure.test_name, failure.message, result.environment_error]);
      if (!found.has(key)) found.set(key, { failure, runs: [], environment: result.environment_error });
      found.get(key).runs.push(result.run_number);
    }
  }
  return [...found.values()];
}

export const Failures = ({ results }) => (
  <>
    {distinct(results).map(({ failure, runs, environment }) => (
      <Part
        key={`${failure.test_name}-${runs[0]}-${failure.message}`}
        title={`${environment ? "Environment error" : "Failure"} in test run ${runs.join(", ")}`}
      >
        <pre tabIndex={0} className="max-h-96 overflow-auto rounded-md bg-canvas p-3 font-mono text-[13px]/6">
          {`${failure.test_name}: ${failure.message}\n${failure.traceback}`.trim().slice(0, 20_000)}
        </pre>
      </Part>
    ))}
    {results.some((result) => result.log_path) && (
      <Part title="Logs on the server">
        <ul className="font-mono text-[13px]/6 break-all">
          {results
            .filter((result) => result.log_path)
            .map((result) => (
              <li key={result.run_number}>
                Test run {result.run_number}: {result.log_path}
              </li>
            ))}
        </ul>
      </Part>
    )}
  </>
);

const SIDES = { test_case_issue: "tests", code_bug: "code" };

/** Triage's answers: { test_name, category, reason, culprit_track, confidence, provisional }. */
export const CausesTable = ({ items }) => (
  <Table
    head={["Test", "Cause", "Side", "Certainty", "Reason"]}
    rows={items.map((item) => {
      const side = SIDES[item.category] ?? item.culprit_track;
      return [
        item.test_name,
        CATEGORIES[item.category] ?? words(item.category),
        side ? <TrackName track={side}>{label(side)}</TrackName> : item.category === "environment" ? "Neither" : "Unknown",
        certainty(item),
        item.reason,
      ];
    })}
  />
);

function certainty({ confidence, provisional }) {
  const share = confidence == null ? "" : `${Math.round(confidence * 100)}%`;
  if (provisional) return share ? `${share}, not certain` : "Not certain";
  return share || "Not given";
}
