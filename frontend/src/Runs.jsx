import { useEffect, useState } from "react";
import { api } from "./api.js";
import { time, TRACKS } from "./format.js";
import { useAction, useLoad } from "./hooks.js";
import { Button, CodeBlock, Field, Loading, Notice, Problem, Table, Tabs } from "./ui.jsx";

const EXPERT_ROLES = ["human_expert", "admin"];
const STATUS = {
  generating: "Writing the code and the tests",
  reviewing: "Reviewing",
  running: "Running the tests",
  healing: "Healing",
  awaiting_approval: "Waiting for approval",
  escalated: "Escalated to a human",
  passed: "Verified",
  taken_over: "Taken over",
};
const TONE = { passed: "good", escalated: "bad", awaiting_approval: "warn" };
const IN_PROGRESS = ["generating", "reviewing", "running", "healing"];
const DECISIONS = { approved: "Approved", rejected: "Rejected", taken_over: "Taken over" };
const CATEGORIES = {
  test_case_issue: "Test case issue",
  code_bug: "Code bug",
  flaky: "Flaky",
  environment: "Environment",
};
const REFRESH_MS = 5000;
const label = (track) => TRACKS[track].label;

export default function Runs({ story, site, user, connections, linked, onRun }) {
  const { data: history, error, loading, reload } = useLoad(() => api.runs(story.key, site), []);
  if (loading) return <Loading>Loading runs</Loading>;
  if (!history) return <Problem error={error} />;

  const chosen = history.find((run) => run.run_id === linked) ?? history[0];
  const missing = (connections?.parts ?? []).filter((part) => !part.connected);
  const started = async (run) => {
    await reload();
    onRun(run.run_id);
  };
  return (
    <div className="space-y-6">
      {missing.length > 0 && (
        <Notice tone="warn">
          Runs cannot start yet. Not connected: {missing.map((part) => part.name).join(", ")}.
        </Notice>
      )}
      <Start story={story} site={site} onStarted={started} />
      <Problem error={error} />
      {!chosen && <Notice>No runs yet.</Notice>}
      {linked && chosen && chosen.run_id !== linked && (
        <Notice tone="warn">
          The linked run was not found. These are the other runs of this story.
        </Notice>
      )}
      {chosen && (
        <>
          <Field label={`Run history (${history.length})`}>
            {(props) => (
              <select {...props} value={chosen.run_id} onChange={(event) => onRun(event.target.value)}>
                {history.map((run) => (
                  <option key={run.run_id} value={run.run_id}>
                    {time(run.created_at)}, {STATUS[run.status]}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Run key={chosen.run_id} id={chosen.run_id} user={user} onChanged={reload} />
        </>
      )}
    </div>
  );
}

function Start({ story, site, onStarted }) {
  const [skeleton, setSkeleton] = useState("");
  const { busy, error, act } = useAction();
  const submit = async (event) => {
    event.preventDefault();
    const run = await act("start", () => api.startRun(story.key, site, skeleton));
    if (run) onStarted(run);
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field
        label="Interface in solution.py"
        hint="The code and the tests are written separately, so both need the same names."
      >
        {(props) => (
          <input
            {...props}
            className={`${props.className} font-mono`}
            maxLength={2000}
            placeholder="def shipping_fee(weight_kg):"
            value={skeleton}
            onChange={(event) => setSkeleton(event.target.value)}
          />
        )}
      </Field>
      <Button type="submit" variant="primary" disabled={!skeleton.trim()} busy={busy && "Starting…"}>
        Start a run
      </Button>
      <Problem error={error} />
    </form>
  );
}

function Run({ id, user, onChanged }) {
  const { data: run, error, loading, reload } = useLoad(() => api.run(id), [id]);
  const { busy, error: problem, act } = useAction();
  const status = run?.status;
  const working = IN_PROGRESS.includes(status);

  useEffect(() => {
    if (!working) return;
    const timer = setInterval(reload, REFRESH_MS);
    return () => clearInterval(timer);
  }, [working, reload]);
  // The history shows each run's status, so it must follow this one.
  useEffect(() => {
    if (status) onChanged();
  }, [status, onChanged]);

  if (loading) return <Loading>Loading this run</Loading>;
  if (!run) return <Problem error={error} />;

  const decide = (action, body) =>
    act(action, async () => {
      try {
        await api.decide(id, action, body);
      } finally {
        await reload(); // also after a refusal: someone else may have changed the run
      }
      return true;
    });
  const expert = EXPERT_ROLES.includes(user.role);
  return (
    <div className="space-y-6">
      <Summary run={run} working={working} />
      <Problem error={problem ?? error} />
      <JiraComment run={run} busy={busy} decide={decide} />
      {expert && run.status === "escalated" && <TakeOver busy={busy} decide={decide} />}
      {expert && run.status === "awaiting_approval" && (
        <Review key={run.decisions.length} run={run} busy={busy} decide={decide} />
      )}
      {!expert && ["awaiting_approval", "escalated"].includes(run.status) && (
        <Notice>A human expert has to decide about this run.</Notice>
      )}
      {run.attempts.length > 0 && (
        <section>
          <h2 className="mb-2 text-lg font-bold">Attempts</h2>
          <div className="divide-y divide-line rounded-md border border-line bg-white">
            {run.attempts.map((attempt) => (
              <Attempt key={attempt.number} run={run} attempt={attempt} />
            ))}
          </div>
        </section>
      )}
      {run.tests && run.code && <Selected run={run} />}
      {run.artifact_ids.length > 0 && <Files key={run.artifact_ids.length} run={run} />}
    </div>
  );
}

function Summary({ run, working }) {
  return (
    <section className="space-y-3">
      <Notice tone={TONE[run.status]}>
        <strong>{STATUS[run.status]}</strong>
        {working && ". This page refreshes by itself."}
      </Notice>
      {run.escalation_reason && <p>Reason: {run.escalation_reason}</p>}
      <p className="text-muted">
        Started {time(run.created_at)}
        {run.started_by && ` by ${run.started_by.name}`}. Heals used: {run.heals_used} of{" "}
        {run.max_heals}.
      </p>
      {run.decisions.map((decision, index) => (
        <p key={index} className="whitespace-pre-line">
          <strong>{DECISIONS[decision.action]}</strong> {time(decision.at)}
          {decision.expert && ` by ${decision.expert.name}`}
          {decision.tracks.length > 0 && ` (${decision.tracks.map(label).join(", ")})`}
          {decision.feedback && `: ${decision.feedback}`}
        </p>
      ))}
    </section>
  );
}

function JiraComment({ run, busy, decide }) {
  if (!["passed", "escalated", "taken_over"].includes(run.status)) return null;
  const comment = run.jira_comment;
  if (comment?.status === "posted")
    return <p className="text-muted">The outcome was posted to Jira.</p>;
  return (
    <div className="space-y-3">
      {comment?.status === "failed" ? (
        <Notice tone="warn">The outcome could not be posted to Jira. {comment.error}</Notice>
      ) : (
        <p className="text-muted">The outcome is not in Jira yet.</p>
      )}
      <Button
        disabled={Boolean(busy)}
        busy={busy === "jira-comment" && "Posting…"}
        onClick={() => decide("jira-comment")}
      >
        Post to Jira
      </Button>
    </div>
  );
}

const TakeOver = ({ busy, decide }) => (
  <section className="space-y-3 rounded-md border border-line bg-white p-5">
    <h2 className="text-lg font-bold">Your decision</h2>
    <p>Taking over means that you finish this story by hand. It cannot be undone.</p>
    <Button
      variant="primary"
      disabled={Boolean(busy)}
      busy={busy === "take-over" && "Taking over…"}
      onClick={() => decide("take-over")}
    >
      Take over
    </Button>
  </section>
);

function Review({ run, busy, decide }) {
  const [tracks, setTracks] = useState([]);
  const [feedback, setFeedback] = useState("");
  const toggle = (track) =>
    setTracks((old) => (old.includes(track) ? old.filter((item) => item !== track) : [...old, track]));
  const reject = (event) => {
    event.preventDefault();
    decide("reject", { tracks, feedback });
  };
  return (
    <section className="space-y-4 rounded-md border border-line bg-white p-5">
      <h2 className="text-lg font-bold">Your decision</h2>
      <p>Read the evidence below first.</p>
      <Button
        variant="primary"
        disabled={Boolean(busy)}
        busy={busy === "approve" && "Approving…"}
        onClick={() => decide("approve")}
      >
        Approve
      </Button>
      <form onSubmit={reject} className="space-y-4 border-t border-line pt-4">
        <fieldset>
          <legend className="mb-1 text-sm font-semibold">What must be written again?</legend>
          <div className="flex gap-6">
            {Object.keys(TRACKS).map((track) => (
              <label key={track} className="flex min-h-10 items-center gap-2">
                <input
                  type="checkbox"
                  className="size-4 accent-accent"
                  checked={tracks.includes(track)}
                  onChange={() => toggle(track)}
                />
                {label(track)}
              </label>
            ))}
          </div>
        </fieldset>
        <Field
          label="What is wrong?"
          hint={`Heals left: ${run.max_heals - run.heals_used}. Each choice uses one. With too few left, the run is escalated.`}
        >
          {(props) => (
            <textarea
              {...props}
              rows={4}
              maxLength={10000}
              value={feedback}
              onChange={(event) => setFeedback(event.target.value)}
            />
          )}
        </Field>
        <Button
          type="submit"
          variant="danger"
          disabled={!tracks.length || !feedback.trim() || Boolean(busy)}
          busy={busy === "reject" && "Rejecting…"}
        >
          Reject
        </Button>
      </form>
    </section>
  );
}

function Attempt({ run, attempt }) {
  const results = run.run_results.filter((result) => attempt.run_numbers.includes(result.run_number));
  const passed = results.filter((result) => result.passed).length;
  const written = attempt.tracks.map((track) => label(track).toLowerCase()).join(" and ");
  const outcome = results.length ? `${passed} of ${results.length} test runs passed` : "tests not run";
  return (
    <details>
      <summary className="px-4 py-3 hover:bg-canvas">
        <span className="font-semibold">Attempt {attempt.number}</span>
        <span className="text-muted">
          : wrote {written}, {outcome}
        </span>
      </summary>
      <div className="space-y-5 px-4 pt-1 pb-5">
        {attempt.scores.length > 0 && (
          <Part title="Scores">
            <Table
              head={["Track", "Model", "Score", "Feedback"]}
              rows={attempt.scores.map((score) => [
                label(score.track),
                score.model,
                score.score.toFixed(2),
                score.feedback,
              ])}
            />
          </Part>
        )}
        {results.flatMap((result) =>
          result.failures.map((failure, index) => (
            <Part
              key={`${result.run_number}-${index}`}
              title={`Failure in test run ${result.run_number}`}
            >
              <pre
                tabIndex={0}
                className="overflow-x-auto rounded-md bg-canvas p-3 font-mono text-[13px]/6"
              >
                {`${failure.test_name}: ${failure.message}\n${failure.traceback}`.trim()}
              </pre>
            </Part>
          )),
        )}
        {attempt.triage.length > 0 && (
          <Part title="Cause of the failures">
            <Table
              head={["Test", "Cause", "Reason"]}
              rows={attempt.triage.map((item) => [
                item.test_name,
                CATEGORIES[item.category],
                item.reason,
              ])}
            />
          </Part>
        )}
        {Object.entries(attempt.feedback).map(([track, text]) => (
          <Part key={track} title={`Feedback for the ${label(track).toLowerCase()}`}>
            <p className="whitespace-pre-line">{text}</p>
          </Part>
        ))}
      </div>
    </details>
  );
}

const Part = ({ title, children }) => (
  <div>
    <h3 className="mb-1 font-semibold">{title}</h3>
    {children}
  </div>
);

function Selected({ run }) {
  const [track, setTrack] = useState("code");
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Selected files</h2>
      <Tabs
        label="Selected file"
        options={{ code: "Code", tests: "Tests" }}
        value={track}
        onChange={setTrack}
      />
      <CodeBlock name={TRACKS[track].file} content={run[track].content} />
    </section>
  );
}

function Files({ run }) {
  const { data: files, error, loading } = useLoad(() => api.files(run.run_id), []);
  const [chosen, setChosen] = useState(null);
  const file = files?.find((item) => item.id === chosen) ?? files?.[0];
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Saved files</h2>
      {loading && <Loading />}
      <Problem error={error} />
      {file && (
        <>
          <Field label="File">
            {(props) => (
              <select {...props} value={file.id} onChange={(event) => setChosen(Number(event.target.value))}>
                {files.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.file_name}, {time(item.created_at)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <FileContent key={file.id} run={run.run_id} file={file} />
        </>
      )}
    </section>
  );
}

function FileContent({ run, file }) {
  const { data, error, loading } = useLoad(() => api.file(run, file.id), []);
  if (loading) return <Loading>Loading {file.file_name}</Loading>;
  if (error) return <Problem error={error} />;
  return <CodeBlock name={file.file_name} content={data} />;
}
