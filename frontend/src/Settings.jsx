import { useState } from "react";
import { api } from "./api.js";
import { useAction, useLoad } from "./hooks.js";
import { Button, Field, Loading, Notice, Problem } from "./ui.jsx";

const ROLES = { team_lead: "Team lead", human_expert: "Human expert", admin: "Administrator" };

export default function Settings({ user }) {
  const { data, error, loading } = useLoad(api.config, []);
  return (
    <main className="mx-auto w-full max-w-3xl space-y-6 px-4 py-8 sm:px-8">
      <Connections />
      <h1 className="border-t border-line pt-8 text-2xl font-bold tracking-tight">
        Pipeline settings
      </h1>
      {loading && <Loading />}
      <Problem error={error} />
      {data && <Form config={data} />}
      <Team me={user} />
    </main>
  );
}

function Connections() {
  const { data, error, loading, reload } = useLoad(api.connections, []);
  const { busy, error: problem, act } = useAction();
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const connect = (event) => {
    event.preventDefault();
    act("connect", async () => {
      await api.connectModelB(url, key);
      setUrl("");
      setKey("");
      await reload();
    });
  };
  const disconnect = () =>
    act("disconnect", async () => {
      await api.disconnectModelB();
      await reload();
    });
  return (
    <section className="space-y-5">
      <h1 className="text-2xl font-bold tracking-tight">Connections</h1>
      {loading && <Loading>Checking connections</Loading>}
      <Problem error={error} />
      {data && (
        <>
          <Notice tone={data.model_b_ready ? "good" : "warn"}>
            {data.model_b_ready
              ? "Model B is running and connected."
              : "Model B does not answer. Start it on Colab, then enter its address below."}
          </Notice>
          <div>
            <h2 className="mb-2 text-lg font-bold">Parts that a run needs</h2>
            <ul className="divide-y divide-line rounded-md border border-line bg-white">
              {data.parts.map((part) => (
                <li key={part.name} className="flex justify-between gap-4 px-4 py-2.5">
                  <span>{part.name}</span>
                  <span className={part.connected ? "font-semibold text-good" : "text-muted"}>
                    {part.connected ? "Connected" : "Not connected yet"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
      <form onSubmit={connect} className="space-y-4">
        <h2 className="text-lg font-bold">Connect Model B</h2>
        <Field label="Address" hint="MODEL_B_URL from the Colab notebook. It changes every time.">
          {(props) => (
            <input
              {...props}
              type="url"
              required
              placeholder="https://name.trycloudflare.com"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
            />
          )}
        </Field>
        <Field label="Key" hint="MODEL_B_API_KEY from the notebook. It is stored encrypted.">
          {(props) => (
            <input
              {...props}
              type="password"
              required
              autoComplete="off"
              value={key}
              onChange={(event) => setKey(event.target.value)}
            />
          )}
        </Field>
        <Problem error={problem} />
        <div className="flex flex-wrap gap-3">
          <Button
            type="submit"
            variant="primary"
            disabled={Boolean(busy)}
            busy={busy === "connect" && "Trying Model B…"}
          >
            Test and connect
          </Button>
          {data?.model_b_saved && (
            <Button
              disabled={Boolean(busy)}
              busy={busy === "disconnect" && "Removing…"}
              onClick={disconnect}
            >
              Remove saved address
            </Button>
          )}
        </div>
      </form>
    </section>
  );
}

function Team({ me }) {
  const { data: users, error, loading, reload } = useLoad(api.users, []);
  const { busy, error: problem, act } = useAction();
  const change = (id, role) =>
    act(id, async () => {
      await api.setRole(id, role);
      await reload();
    });
  return (
    <section className="space-y-3 border-t border-line pt-8">
      <h2 className="text-2xl font-bold tracking-tight">Team</h2>
      <p className="text-muted">
        Human experts and administrators can approve or reject runs. People appear here after they
        sign in once.
      </p>
      {loading && <Loading />}
      <Problem error={problem ?? error} />
      <ul className="divide-y divide-line rounded-md border border-line bg-white">
        {users?.map((person) => (
          <li key={person.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
            <div className="min-w-0 flex-1 basis-52">
              <p className="truncate font-semibold">{person.name}</p>
              <p className="truncate text-sm text-muted">{person.email}</p>
            </div>
            {person.id === me.id ? (
              <span className="text-muted">{ROLES[person.role]} (you)</span>
            ) : (
              <select
                aria-label={`Role of ${person.name}`}
                className="min-h-10 rounded-md border border-line bg-white px-3"
                value={person.role}
                disabled={busy !== null}
                onChange={(event) => change(person.id, event.target.value)}
              >
                {Object.entries(ROLES).map(([role, name]) => (
                  <option key={role} value={role}>
                    {name}
                  </option>
                ))}
              </select>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

const withIds = (rows) => rows.map((row) => ({ ...row, id: crypto.randomUUID() }));

function Form({ config }) {
  const [values, setValues] = useState(config);
  const [large, setLarge] = useState(config.heal_rules.large_stories);
  const [steps, setSteps] = useState(() => withIds(config.heal_rules.by_points));
  const [caps, setCaps] = useState(() => withIds(config.heal_rules.priority_caps));
  const [saved, setSaved] = useState(false);
  const { busy, error, act } = useAction();

  const number = (name, label, rest) => (
    <Field label={label}>
      {(props) => (
        <input
          {...props}
          type="number"
          required
          min={1}
          step={1}
          {...rest}
          value={values[name]}
          onChange={(event) => setValues({ ...values, [name]: event.target.value })}
        />
      )}
    </Field>
  );

  const submit = async (event) => {
    event.preventDefault();
    setSaved(false);
    const result = await act("save", () =>
      api.updateConfig({
        threshold: Number(values.threshold),
        pass_runs: Number(values.pass_runs),
        max_reruns: Number(values.max_reruns),
        max_heals_default: Number(values.max_heals_default),
        heal_rules: {
          by_points: steps.map((row) => ({
            max_points: Number(row.max_points),
            heals: Number(row.heals),
          })),
          large_stories: Number(large),
          priority_caps: caps.map((row) => ({ priority: row.priority, heals: Number(row.heals) })),
        },
      }),
    );
    if (result) setSaved(true);
  };

  return (
    <form onSubmit={submit} onChange={() => setSaved(false)} className="space-y-8">
      <div className="grid gap-5 sm:grid-cols-2">
        {number("threshold", "Lowest accepted score", { min: 0, max: 1, step: "any" })}
        {number("pass_runs", "Test runs that must pass")}
        {number("max_reruns", "Re-runs after an environment error")}
        {number("max_heals_default", "Heals for a story without story points")}
      </div>
      <Rows
        title="Heals by story size"
        hint="Smallest stories first. A story uses the first row that is large enough."
        rows={steps}
        setRows={setSteps}
        field={{ name: "max_points", label: "Up to story points", type: "number", min: 0.5, step: "any" }}
      />
      <Field label="Heals for larger stories">
        {(props) => (
          <input
            {...props}
            type="number"
            required
            min={1}
            value={large}
            onChange={(event) => setLarge(event.target.value)}
          />
        )}
      </Field>
      <Rows
        title="Highest number of heals by priority"
        hint="Priorities that are not listed have no limit of their own."
        rows={caps}
        setRows={setCaps}
        field={{ name: "priority", label: "Jira priority", type: "text", maxLength: 50 }}
      />
      <Problem error={error} />
      {saved && <Notice tone="good">Settings saved. Runs in progress keep the old ones.</Notice>}
      <Button type="submit" variant="primary" busy={busy && "Saving…"}>
        Save settings
      </Button>
    </form>
  );
}

function Rows({ title, hint, rows, setRows, field }) {
  const { name, label, ...input } = field;
  const change = (id, key, value) =>
    setRows(rows.map((row) => (row.id === id ? { ...row, [key]: value } : row)));
  return (
    <fieldset className="space-y-3">
      <legend className="text-lg font-bold">{title}</legend>
      <p className="text-muted">{hint}</p>
      {rows.map((row) => (
        <div key={row.id} className="grid grid-cols-[1fr_1fr_auto] items-end gap-3">
          <Field label={label}>
            {(props) => (
              <input
                {...props}
                {...input}
                required
                value={row[name]}
                onChange={(event) => change(row.id, name, event.target.value)}
              />
            )}
          </Field>
          <Field label="Heals">
            {(props) => (
              <input
                {...props}
                type="number"
                required
                min={1}
                value={row.heals}
                onChange={(event) => change(row.id, "heals", event.target.value)}
              />
            )}
          </Field>
          <Button
            aria-label={`Remove ${row[name] || "this row"}`}
            onClick={() => setRows(rows.filter((item) => item.id !== row.id))}
          >
            Remove
          </Button>
        </div>
      ))}
      <Button
        disabled={rows.length >= 20}
        onClick={() => setRows([...rows, ...withIds([{ [name]: "", heals: 1 }])])}
      >
        Add a row
      </Button>
    </fieldset>
  );
}
