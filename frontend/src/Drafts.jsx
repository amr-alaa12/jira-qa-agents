import { useState } from "react";
import { api } from "./api.js";
import { time, TRACKS } from "./format.js";
import { useAction, useLoad } from "./hooks.js";
import { Button, CodeBlock, Field, Loading, Notice, Problem, Tabs } from "./ui.jsx";

const TRACK_NAMES = Object.fromEntries(Object.entries(TRACKS).map(([key, { label }]) => [key, label]));

export default function Drafts({ story, site, connections }) {
  const { data: drafts, error, loading, reload } = useLoad(() => api.drafts(story.key, site), []);
  const [typed, setTyped] = useState(null);
  const [track, setTrack] = useState("code");
  const [chosen, setChosen] = useState({});
  const { busy, error: problem, act } = useAction();

  if (loading) return <Loading>Loading drafts</Loading>;
  if (!drafts) return <Problem error={error} />;

  const skeleton = typed ?? drafts[0]?.interface_skeleton ?? "";
  const ready = Boolean(skeleton.trim() && story.acceptance_criteria.length);
  const write = (name, body) =>
    act(name, async () => {
      const draft = await api.createDraft(story.key, site, body);
      await reload();
      setTrack(draft.track);
      setChosen((old) => ({ ...old, [draft.track]: draft.id }));
      return draft;
    });

  const mine = drafts.filter((draft) => draft.track === track);
  const draft = mine.find((item) => item.id === chosen[track]) ?? mine[0];
  return (
    <div className="space-y-6">
      <div className="space-y-4">
        <Field
          label="Interface in solution.py"
          hint="The function or class to write. The code and the tests are written separately, so both need the same names."
        >
          {(props) => (
            <input
              {...props}
              className={`${props.className} font-mono`}
              maxLength={2000}
              placeholder="def shipping_fee(weight_kg):"
              value={skeleton}
              onChange={(event) => setTyped(event.target.value)}
            />
          )}
        </Field>
        {connections?.model_b_ready === false && (
          <Notice tone="warn">
            Model B is not running, so it cannot write now. Start it on Colab, then ask an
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
        {busy && <Notice>Model B is writing. This can take a few minutes, so keep this page open.</Notice>}
        <Problem error={problem ?? error} />
      </div>

      {drafts.length === 0 ? (
        <Notice>No drafts yet. Enter the interface, then write the code or the tests.</Notice>
      ) : (
        <div className="space-y-4">
          <Notice tone="warn">
            Drafts have not been run or reviewed. Check them before you use them.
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
              <CodeBlock name={TRACKS[track].file} content={draft.content} />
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
      <Field label="What should Model B fix?">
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
