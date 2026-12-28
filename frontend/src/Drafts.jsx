import { useState } from "react";
import { api } from "./api.js";
import { time, TRACKS } from "./format.js";
import { useAction } from "./hooks.js";
import TestTable from "./TestTable.jsx";
import { Button, CodeBlock, Field, Interface, Notice, Problem, Tabs } from "./ui.jsx";

const TRACK_NAMES = Object.fromEntries(Object.entries(TRACKS).map(([key, { label }]) => [key, label]));

/** The files that one model wrote for a story. `model` is A or B; `all` holds the drafts of both, and
 * `typed` the interface, which both models share. */
export default function Drafts({ story, site, model, running, all, reload, typed, onType }) {
  const drafts = all.filter((draft) => draft.model === model);
  const [track, setTrack] = useState("code");
  const [chosen, setChosen] = useState({});
  const [fresh, setFresh] = useState(null); // the draft that was written just now
  const { busy, error: problem, act } = useAction();

  const skeleton = typed ?? all[0]?.interface_skeleton ?? api.example?.(story.key) ?? "";
  const ready = Boolean(skeleton.trim() && story.acceptance_criteria.length);
  const write = (name, body) =>
    act(name, async () => {
      const draft = await api.createDraft(story.key, site, { ...body, ...(model !== "B" && { model }) });
      await reload();
      setTrack(draft.track);
      setFresh(draft.id);
      setChosen((old) => ({ ...old, [draft.track]: draft.id }));
      return draft;
    });

  const mine = drafts.filter((draft) => draft.track === track);
  const draft = mine.find((item) => item.id === chosen[track]) ?? mine[0];
  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <Interface value={skeleton} onChange={onType} />
        {running === false && (
          <Notice tone="warn">
            Model {model} is not running, so it cannot write now. Start its server, then ask an
            administrator to connect it in Settings.
          </Notice>
        )}
        <div className="flex flex-wrap gap-3">
          {Object.entries(TRACKS).map(([key, { label }]) => (
            <Button
              key={key}
              variant="primary"
              disabled={!ready || Boolean(busy)}
              busy={busy === key && `Writing ${label.toLowerCase()}…`}
              onClick={() => write(key, { track: key, interface_skeleton: skeleton })}
            >
              Write {label.toLowerCase()}
            </Button>
          ))}
        </div>
        {busy && <Notice>Model {model} is writing. This can take a few minutes, so keep this page open.</Notice>}
        <Problem error={problem} />
      </div>

      {drafts.length === 0 ? (
        <p className="text-muted">No drafts yet. Enter the interface, then write the code or the tests.</p>
      ) : (
        <div className="space-y-4">
          <Notice tone="warn">
            Drafts are not part of a run. Score and test them here, or check them yourself.
          </Notice>
          <Tabs label="File" options={TRACK_NAMES} value={track} onChange={setTrack} />
          {draft ? (
            <>
              <Field label="Draft">
                {(props) => (
                  <select
                    {...props}
                    value={draft.id}
                    onChange={(event) => setChosen({ ...chosen, [track]: Number(event.target.value) })}
                  >
                    {mine.map((item) => (
                      <option key={item.id} value={item.id}>
                        #{item.id}, {time(item.created_at)}
                        {item.fixed_from ? `, fixes #${item.fixed_from}` : ""}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              {!draft.is_valid_python && (
                <Notice tone="bad">This draft is not valid Python. It may have been cut off.</Notice>
              )}
              {draft.feedback && (
                <p className="max-w-prose whitespace-pre-line text-muted">Asked to fix: {draft.feedback}</p>
              )}
              {track === "tests" && draft.is_valid_python && <TestTable content={draft.content} />}
              <CodeBlock
                key={`file-${draft.id}`}
                name={TRACKS[track].file}
                content={draft.content}
                fresh={draft.id === fresh}
              />
              <Fix key={draft.id} draft={draft} busy={busy} write={write} />
            </>
          ) : (
            <p className="text-muted">No {TRACK_NAMES[track].toLowerCase()} yet.</p>
          )}
        </div>
      )}
    </div>
  );
}

function Fix({ draft, busy, write }) {
  const [feedback, setFeedback] = useState("");
  const submit = (event) => {
    event.preventDefault();
    write("fix", {
      track: draft.track,
      interface_skeleton: draft.interface_skeleton,
      fix_draft_id: draft.id,
      feedback,
    });
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label={`What should Model ${draft.model} fix?`}>
        {(props) => (
          <textarea
            {...props}
            rows={4}
            maxLength={10000}
            placeholder="Paste the pytest output or describe the problem."
            value={feedback}
            onChange={(event) => setFeedback(event.target.value)}
          />
        )}
      </Field>
      <Button type="submit" disabled={!feedback.trim() || Boolean(busy)} busy={busy === "fix" && "Fixing…"}>
        Fix this draft
      </Button>
    </form>
  );
}
