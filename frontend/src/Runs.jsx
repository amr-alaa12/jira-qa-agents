import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { api } from "./api.js";
import { clock, isRecent, time, trackName as label, TRACKS, words } from "./format.js";
import { useAction, useLoad, useRefresh } from "./hooks.js";
import Pipeline, { stage } from "./Pipeline.jsx";
import { CausesTable, Failures, Marks, outcome, Part } from "./Results.jsx";
import TestTable from "./TestTable.jsx";
import { Button, CodeBlock, Field, Fold, Interface, Loading, Notice, Problem, Rows, Table, Tabs, TrackName } from "./ui.jsx";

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
const TONE = { passed: "text-good", escalated: "text-bad", taken_over: "text-bad" };
const EXPLAIN = {
  generating: "Two models write each file. Neither side sees the other's work.",
  reviewing: "A third model scores every file and keeps the best one of each side.",
  running: "The tests run against the code several times, to find flaky tests.",
  healing: "Only the side that failed is written again, with the reason it failed.",
  awaiting_approval: "All tests passed. A human expert reads the evidence and decides.",
  passed: "A human expert approved this run.",
  taken_over: "A human expert finishes this story by hand.",
};
const IN_PROGRESS = ["generating", "reviewing", "running", "healing"];
const OUTCOMES = ["passed", "escalated", "taken_over"];
const DECISIONS = { approved: "Approved", rejected: "Rejected", taken_over: "Taken over" };
const KINDS = { report: "Report", tests: "Tests", code: "Code", log: "Log" };
const statusName = (status) => STATUS[status] ?? words(status);

/** How often to read a run again, in milliseconds. Undefined: nothing can change any more. */
function pace(run) {
  if (!run) return undefined;
  if (IN_PROGRESS.includes(run.status)) return api.refreshMs;
  const comment = run.jira_comment;
  // The outcome is posted to Jira just after the run ends.
  if (OUTCOMES.includes(run.status) && (comment?.status === "posting" || (!comment && isRecent(run.updated_at, 1))))
    return api.refreshMs;
  // Somebody else may decide about it.
  return ["passed", "taken_over"].includes(run.status) ? undefined : api.refreshMs * 6;
}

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
  const start = (before) => (
    <Start story={story} site={site} before={before} onStarted={started} onFailed={reload} />
  );
  return (
    <div className="space-y-6">
      {missing.length > 0 && (
        <Notice tone="warn">
          Runs cannot start yet. Not connected: {missing.map((part) => part.name).join(", ")}. This message
          goes away by itself when they are.
        </Notice>
      )}
      <Problem error={error} />
      {linked && chosen && chosen.run_id !== linked && (
        <Notice tone="warn">
          The linked run was not found. These are the other runs of this story.
        </Notice>
      )}
      {chosen ? (
        <>
          {history.length > 1 && (
            <Field label={`Run history (${history.length})`}>
              {(props) => (
                <select {...props} value={chosen.run_id} onChange={(event) => onRun(event.target.value)}>
                  {history.map((run) => (
                    <option key={run.run_id} value={run.run_id}>
                      {time(run.created_at)}, {statusName(run.status)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <Run key={chosen.run_id} id={chosen.run_id} user={user} onChanged={reload}>
            {(run) => (
              <Rows>
                <Fold summary={<span className="font-semibold">Start another run</span>}>
                  {start(run.interface_skeleton)}
                </Fold>
              </Rows>
            )}
          </Run>
        </>
      ) : (
        <>
          <p className="max-w-prose text-muted">
            No runs yet. A run writes the code and the tests, checks them against each other and
            ends with a human expert.
          </p>
          {start()}
        </>
      )}
    </div>
  );
}

function Start({ story, site, before, onStarted, onFailed }) {
  const [skeleton, setSkeleton] = useState(() => before || api.example?.(story.key) || "");
  const { busy, error, act } = useAction();
  const submit = async (event) => {
    event.preventDefault();
    const run = await act("start", () => api.startRun(story.key, site, skeleton));
    if (run) onStarted(run);
    else onFailed(); // perhaps somebody else has started one
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <Interface value={skeleton} onChange={setSkeleton} />
      <Button type="submit" variant="primary" disabled={!skeleton.trim() || !story.acceptance_criteria.length} busy={busy && "Starting…"}>
        Start a run
      </Button>
      <Problem error={error} />
    </form>
  );
}

function Run({ id, user, onChanged, children }) {
  const { data: run, error, loading, reload } = useLoad(() => api.run(id), [id]);
  const { busy, error: problem, act } = useAction();
  const status = run?.status;
  const working = IN_PROGRESS.includes(status);

  useRefresh(reload, pace(run));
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
    <div className="arrive space-y-8">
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
          <Rows>
            {run.attempts.map((attempt) => (
              <Attempt key={attempt.number} run={run} attempt={attempt} />
            ))}
          </Rows>
        </section>
      )}
      {(run.tests || run.code || run.candidates?.length > 0) && <Written run={run} />}
      {run.events?.length > 0 && <Events events={run.events} />}
      {run.artifact_ids.length > 0 && <Files key={run.artifact_ids.length} run={run} />}
      {!working && run.status !== "awaiting_approval" && children(run)}
    </div>
  );
}

function Summary({ run, working }) {
  const heals = `${run.heals_used} of ${run.max_heals} heals used`;
  const tracks = run.attempts.at(-1)?.tracks ?? [];
  const again = run.status === "generating" && tracks.length === 1;
  const title = again ? `Writing the ${label(tracks[0]).toLowerCase()} again` : statusName(run.status);
  const text = run.status === "escalated" ? run.escalation_reason : EXPLAIN[run.status];
  return (
    <section id="run" className="scroll-mt-4 space-y-4">
      <div className="rounded-2xl border border-line bg-surface">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 px-5 pt-5">
          <div role="status" className="min-h-14 min-w-0 flex-1 basis-72">
            <AnimatePresence mode="popLayout" initial={false}>
              <motion.div
                key={run.status}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.22, ease: [0.23, 1, 0.32, 1] }}
              >
                <h2 className={`text-xl font-bold tracking-tight ${TONE[run.status] ?? ""}`}>
                  {title}
                </h2>
                {text && <p className="max-w-prose text-muted">{text}</p>}
              </motion.div>
            </AnimatePresence>
          </div>
          <Heals run={run} text={heals} />
        </div>
        <div className="px-3 py-5 sm:px-5">
          <Pipeline stage={stage(run)} label={`Pipeline: ${statusName(run.status)}. ${heals}.`} />
        </div>
        <p className="border-t border-line px-5 py-3 text-sm text-muted">
          Started {time(run.created_at)}
          {run.started_by && ` by ${run.started_by.name}`}.
          {run.reruns_used > 0 &&
            ` The tests were run again ${run.reruns_used} ${run.reruns_used === 1 ? "time" : "times"} because the environment failed.`}
          {working && " This page refreshes by itself."}
        </p>
        {run.interface_skeleton && (
          <pre
            tabIndex={0}
            aria-label="Interface in solution.py"
            className="max-h-48 overflow-auto border-t border-line px-5 py-3 font-mono text-[13px]/6"
          >
            {run.interface_skeleton}
          </pre>
        )}
      </div>
      {run.decisions.map((decision, index) => (
        <p key={index} className="break-words whitespace-pre-line">
          <strong>{DECISIONS[decision.action] ?? words(decision.action)}</strong> {time(decision.at)}
          {decision.expert && ` by ${decision.expert.name}`}
          {decision.tracks.length > 0 && ` (${decision.tracks.map(label).join(", ")})`}
          {decision.feedback && `: ${decision.feedback}`}
        </p>
      ))}
    </section>
  );
}

/** One mark for each heal that this story may use. */
const Heals = ({ run, text }) => (
  <div className="flex items-center gap-2.5 text-sm text-muted">
    <span aria-hidden="true" className="flex gap-1">
      {Array.from({ length: Math.min(run.max_heals, 10) }, (_, index) => (
        <span
          key={index}
          className={`h-4 w-1.5 rounded-full transition-colors duration-300 ${
            index < run.heals_used ? "bg-ink" : "bg-line"
          }`}
        />
      ))}
    </span>
    {text}
  </div>
);

function JiraComment({ run, busy, decide }) {
  if (!["passed", "escalated", "taken_over"].includes(run.status)) return null;
  const comment = run.jira_comment;
  if (comment?.status === "posted")
    return <p className="text-muted">The outcome was posted to Jira.</p>;
  if (comment?.status === "posting" && isRecent(comment.at, 10))
    return <p className="text-muted">The outcome is being posted to Jira.</p>;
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
  <section className="space-y-3 rounded-2xl border border-line bg-surface p-5">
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
    <section className="space-y-4 rounded-2xl border border-line bg-surface p-5">
      <h2 className="text-lg font-bold">Your decision</h2>
      <p>Read the evidence below first.</p>
      <Button
        variant="good"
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
                  className="size-4 accent-code"
                  checked={tracks.includes(track)}
                  onChange={() => toggle(track)}
                />
                <TrackName track={track}>{label(track)}</TrackName>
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
  const written = attempt.tracks.map((track) => label(track).toLowerCase()).join(" and ");
  return (
    <Fold
      summary={
        <span>
          <span className="font-semibold">Attempt {attempt.number}</span>
          <span className="text-muted">
            : wrote {written}, {outcome(results)}
          </span>
          <Marks results={results} />
        </span>
      }
    >
      <div className="space-y-5">
        {attempt.scores.length > 0 && (
          <Part title="Scores">
            <Table
              head={["Track", "Model", "Score", "Feedback"]}
              rows={attempt.scores.map((score) => [
                <TrackName track={score.track}>{label(score.track)}</TrackName>,
                score.model,
                score.score.toFixed(2),
                score.feedback,
              ])}
            />
          </Part>
        )}
        <Failures results={results} />
        {attempt.triage.length > 0 && (
          <Part title="Cause of the failures">
            <CausesTable items={causes(run, attempt)} />
          </Part>
        )}
        {Object.entries(attempt.feedback).map(([track, text]) => (
          <Part key={track} title={`Feedback for the ${label(track).toLowerCase()}`}>
            <p className="break-words whitespace-pre-line">{text}</p>
          </Part>
        ))}
      </div>
    </Fold>
  );
}

/** Each cause in this attempt, with what only the full answer of Triage says. */
function causes(run, attempt) {
  return attempt.triage.map((item) => {
    const full = run.triage_results?.find(
      (other) =>
        other.failure.test_name === item.test_name && other.category === item.category && other.reason === item.reason,
    );
    return { ...full, ...item };
  });
}

/** Every version that was written, with the chosen one first in view. */
function Written({ run }) {
  const [side, setTrack] = useState("code");
  const [picked, setPicked] = useState({});
  const has = (track) => run[track] || run.candidates?.some((item) => item.track === track);
  const track = has(side) ? side : side === "code" ? "tests" : "code";
  const kept = run[track];
  const same = (one, other) => one?.model === other?.model && (one?.version ?? 1) === (other?.version ?? 1);
  // Runs from before the versions were saved have only the chosen file.
  const all = run.candidates?.filter((item) => item.track === track) ?? [];
  const versions = (all.length ? all : [kept]).toReversed();
  const name = (item) => `${item.model}-${item.version ?? 1}`;
  const file = versions.find((item) => name(item) === picked[track]) ?? versions.find((item) => same(item, kept)) ?? versions[0];
  const score = (item) =>
    run.scores?.findLast((other) => other.track === track && same(other, item))?.score.toFixed(2);
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-bold">Written files</h2>
      <Tabs
        label="Side"
        options={Object.fromEntries(Object.keys(TRACKS).filter(has).map((key) => [key, label(key)]))}
        value={track}
        onChange={setTrack}
      />
      {versions.length > 1 && (
        <Field label={`Version (${versions.length})`}>
          {(props) => (
            <select
              {...props}
              value={name(file)}
              onChange={(event) => setPicked({ ...picked, [track]: event.target.value })}
            >
              {versions.map((item) => (
                <option key={name(item)} value={name(item)}>
                  Version {item.version ?? 1} by Model {item.model}
                  {score(item) && `, score ${score(item)}`}
                  {same(item, kept) && ", chosen"}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      <p className="text-muted">
        Written by Model {file.model}
        {score(file) && `, with a score of ${score(file)}`}.{" "}
        {same(file, kept) ? "This version was chosen." : "This version was not chosen."}
      </p>
      {track === "tests" && <TestTable content={file.content} />}
      <CodeBlock name={TRACKS[track].file} content={file.content} />
    </section>
  );
}

const STAGES = {
  status: "Status",
  generation: "Writing",
  score: "Score",
  selection: "Choice",
  execution: "Test run",
  classification: "Cause",
  rerun: "Test run repeated",
  feedback: "Feedback",
  heal: "Heal",
  approval: "Decision",
};

/** The backend's note about a step, for people: "code_bug, provisional=True: why" and long decimals. */
function detail({ stage, detail: text }) {
  if (stage === "status") return statusName(text);
  return text
    .replace(/^(\w+), provisional=(True|False): /, (_, cause, weak) => `${words(cause)}${weak === "True" ? ", not certain" : ""}: `)
    .replace(/^(\w+): /, (_, source) => `${words(source)}: `)
    .replace(/\b\d\.\d{3,}/g, (number) => Number(number).toFixed(2));
}

/** Everything that the backend wrote down about this run, oldest first. */
function Events({ events }) {
  const where = (event) =>
    [
      event.track && label(event.track),
      event.model && `Model ${event.model}`,
      event.version && `version ${event.version}`,
      event.run_number && `run ${event.run_number}`,
    ]
      .filter(Boolean)
      .join(", ");
  return (
    <Rows>
      <Fold
        summary={
          <span>
            <span className="font-semibold">Every step</span>
            <span className="text-muted">: {events.length} entries</span>
          </span>
        }
      >
        <div className="max-h-[32rem] overflow-y-auto">
          <Table
            head={["Time", "Step", "What", "Details"]}
            rows={events.map((event) => [
              <span className="whitespace-nowrap tabular-nums">{clock(event.timestamp)}</span>,
              STAGES[event.stage] ?? words(event.stage),
              where(event),
              detail(event),
            ])}
          />
        </div>
      </Fold>
    </Rows>
  );
}

function Files({ run }) {
  const { data, error, loading } = useLoad(() => api.files(run.run_id), []);
  // Newest first. The report that people read is what the expert needs, so it is open at the start.
  const files = useMemo(() => data?.toReversed(), [data]);
  const [chosen, setChosen] = useState(null);
  const file = files?.find((item) => item.id === chosen) ?? files?.find((item) => item.file_name.endsWith(".md")) ?? files?.[0];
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
                    {KINDS[item.kind] ?? words(item.kind)}: {item.file_name}, {time(item.created_at)}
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
