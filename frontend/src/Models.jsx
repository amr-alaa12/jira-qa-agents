import { useState } from "react";
import { api } from "./api.js";
import Drafts from "./Drafts.jsx";
import { time, trackName, TRACKS } from "./format.js";
import { useAction, useLoad } from "./hooks.js";
import { partOfRun, PARTS } from "./parts.js";
import { CausesTable, Failures, Marks, outcome } from "./Results.jsx";
import { Button, Choices, Field, Loading, Notice, Problem } from "./ui.jsx";

/** Every part of the pipeline on its own: write with A or B, score, test, find the cause. */
export default function Models({ story, site, connections, features }) {
  const [chosen, setPart] = useState(null);
  const { data: drafts, error, loading, reload } = useLoad(() => api.drafts(story.key, site), []);
  const [typed, setTyped] = useState(null); // the interface, the same for both models
  const [tested, setTested] = useState(null); // { code, tests, results } of the last test in the sandbox
  if (loading || !features) return <Loading>Loading the models</Loading>;
  if (!drafts) return <Problem error={error} />;

  const part = chosen ?? firstDone(features.use);
  const done = features.use[part];
  const props = { story, site, drafts, tested, setTested };
  return (
    <div className="space-y-6">
      <Choices label="Part" options={options(features.use)} value={part} onChange={setPart} />
      <p className="max-w-prose">{PARTS[part].job}</p>
      {!done && <NotDone name={PARTS[part].name} inRuns={partOfRun(connections, part)?.connected} />}
      <Problem error={error} />
      {/* What is not done yet can be seen, but not used. */}
      <fieldset key={part} disabled={!done} className={`min-w-0 ${done ? "" : "opacity-60"}`}>
        {(part === "model_a" || part === "model_b") && (
          <Drafts
            story={story}
            site={site}
            model={part === "model_a" ? "A" : "B"}
            running={done ? connections?.[`${part}_ready`] : undefined}
            all={drafts}
            reload={reload}
            typed={typed}
            onType={setTyped}
          />
        )}
        {part === "reviewer" && <Reviewer {...props} />}
        {part === "sandbox" && <Sandbox {...props} />}
        {part === "triage" && <Triage {...props} openSandbox={() => setPart("sandbox")} />}
      </fieldset>
    </div>
  );
}

export const firstDone = (done) => Object.keys(done).find((id) => done[id]) ?? "model_b";

export const options = (done, ids = Object.keys(PARTS)) =>
  Object.fromEntries(
    ids.map((id) => [
      id,
      <span key={id}>
        {PARTS[id].name}
        {!done[id] && <span className="font-normal"> (not done)</span>}
      </span>,
    ]),
  );

export const NotDone = ({ name, inRuns }) => (
  <Notice tone="warn">
    <strong>The backend for this is not done yet.</strong>{" "}
    {inRuns
      ? `The ${name} already works inside a run, but it cannot be used on its own yet.`
      : "You can see the screen, but not use it."}{" "}
    It starts to work by itself when the backend is ready.
  </Notice>
);

const fileName = (draft) =>
  `#${draft.id}, ${trackName(draft.track).toLowerCase()} by Model ${draft.model}, ${time(draft.created_at)}`;

/** Chooses one of the drafts; without any, it says where they come from. */
const Pick = ({ label, drafts, value, onChange }) => (
  <Field label={label} hint={drafts.length ? undefined : "No file yet. Write one with Model A or Model B first."}>
    {(props) => (
      <select {...props} value={value ?? ""} onChange={(event) => onChange(Number(event.target.value))}>
        {!drafts.length && <option value="">No files yet</option>}
        {drafts.map((draft) => (
          <option key={draft.id} value={draft.id}>
            {fileName(draft)}
          </option>
        ))}
      </select>
    )}
  </Field>
);

function Reviewer({ story, site, drafts }) {
  const [chosen, setChosen] = useState(null);
  const [scores, setScores] = useState({});
  const { busy, error, act } = useAction();
  const draft = drafts.find((item) => item.id === chosen) ?? drafts[0];
  const score = scores[draft?.id];
  const ask = () =>
    act("score", async () => {
      const answer = await api.score(story.key, site, draft.id);
      setScores((old) => ({ ...old, [draft.id]: answer }));
    });
  return (
    <div className="space-y-4">
      <Pick label="File to score" drafts={drafts} value={draft?.id} onChange={setChosen} />
      <Button variant="primary" disabled={!draft || Boolean(busy)} busy={busy && "Reading the file…"} onClick={ask}>
        Score this file
      </Button>
      <Problem error={error} />
      {score && (
        <section className="arrive space-y-2 rounded-2xl border border-line bg-surface p-5">
          <h2 className="text-xl font-bold tracking-tight">Score {score.score.toFixed(2)}</h2>
          <p className="break-words whitespace-pre-line">{score.feedback || "The Reviewer gave no comment."}</p>
        </section>
      )}
    </div>
  );
}

function Sandbox({ story, site, drafts, tested, setTested }) {
  const [chosen, setChosen] = useState({ code: tested?.code, tests: tested?.tests });
  const { busy, error, act } = useAction();
  const of = (track) => drafts.filter((draft) => draft.track === track);
  const pick = (track) => of(track).find((draft) => draft.id === chosen[track]) ?? of(track)[0];
  const [code, tests] = [pick("code"), pick("tests")];
  const start = () =>
    act("test", async () => {
      setTested(null);
      const results = await api.testDrafts(story.key, site, code.id, tests.id);
      setTested({ code: code.id, tests: tests.id, results });
    });
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        {Object.keys(TRACKS).map((track) => (
          <Pick
            key={track}
            label={trackName(track)}
            drafts={of(track)}
            value={{ code, tests }[track]?.id}
            onChange={(id) => setChosen({ ...chosen, [track]: id })}
          />
        ))}
      </div>
      <Button variant="primary" disabled={!code || !tests || Boolean(busy)} busy={busy && "Running the tests…"} onClick={start}>
        Run the tests
      </Button>
      <Problem error={error} />
      {tested && (
        <section className="arrive space-y-4 rounded-2xl border border-line bg-surface p-5">
          <h2 className="text-lg font-bold">
            {capital(outcome(tested.results))}
            <Marks results={tested.results} />
          </h2>
          <p className="text-muted">
            Code #{tested.code} with tests #{tested.tests}.
          </p>
          <Failures results={tested.results} />
        </section>
      )}
    </div>
  );
}
const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function Triage({ story, site, tested, openSandbox }) {
  const [answer, setAnswer] = useState(null);
  const { busy, error, act } = useAction();
  const failed = tested?.results.some((result) => !result.passed);
  const ask = () =>
    act("triage", async () =>
      setAnswer(await api.findCause(story.key, site, tested.code, tested.tests, tested.results)),
    );
  return (
    <div className="space-y-4">
      {failed ? (
        <p className="text-muted">
          Code #{tested.code} with tests #{tested.tests}: {outcome(tested.results)}.
        </p>
      ) : (
        <p className="text-muted">
          {tested ? "All tests passed, so there is no failure to explain." : "There is no failure to explain yet. Run the tests of two files in the Sandbox first."}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <Button variant="primary" disabled={!failed || Boolean(busy)} busy={busy && "Looking for the cause…"} onClick={ask}>
          Find the cause
        </Button>
        {!failed && <Button onClick={openSandbox}>Open the Sandbox</Button>}
      </div>
      <Problem error={error} />
      {answer && (
        <section className="arrive space-y-3 rounded-2xl border border-line bg-surface p-5">
          <h2 className="text-lg font-bold">Cause of the failures</h2>
          <CausesTable items={answer.map((item) => ({ ...item, test_name: item.failure.test_name }))} />
        </section>
      )}
    </div>
  );
}
