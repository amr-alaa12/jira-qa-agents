import { useState } from "react";
import { api } from "./api.js";
import Drafts from "./Drafts.jsx";
import { useAction, useLoad } from "./hooks.js";
import Runs from "./Runs.jsx";
import TestCases from "./TestCases.jsx";
import { Button, Field, Loading, Notice, Problem, Tabs } from "./ui.jsx";

const SECTIONS = { drafts: "Model B drafts", runs: "Runs", cases: "Test cases (prototype)" };

export default function Stories({ user, place, go }) {
  const sites = user.jira_sites;
  const known = (id) => sites.some((site) => site.id === id);
  const site = [place.site, user.jira_site_id].find(known) ?? sites[0]?.id;
  const { data: stories, error, loading, reload } = useLoad(
    () => (site ? api.stories(site) : []),
    [site],
  );

  const { data: connections } = useLoad(api.connections, []);
  const story = stories?.find((item) => item.key === place.story) ?? stories?.[0];
  const section = SECTIONS[place.section] ? place.section : place.run ? "runs" : "drafts";
  const open = (key) => go({ site, story: key, section });

  return (
    <div className="flex flex-1 flex-col md:grid md:grid-cols-[19rem_minmax(0,1fr)]">
      <aside className="space-y-4 border-b border-line bg-white p-4 md:border-r md:border-b-0">
        <Sync sites={sites} site={site} onSite={(id) => go({ site: id })} onSynced={reload} />
        {stories?.length > 0 && <StoryList stories={stories} chosen={story.key} onOpen={open} />}
      </aside>
      <main className="min-w-0 px-4 py-6 sm:px-8 sm:py-8">
        <div className="mx-auto max-w-4xl space-y-6">
          <Problem error={error} />
          {loading && <Loading>Loading your stories</Loading>}
          {stories?.length === 0 && (
            <Notice>No stories yet. Enter your Jira project key, then sync its stories.</Notice>
          )}
          {story && (
            <>
              {place.story && place.story !== story.key && (
                <Notice tone="warn">
                  {place.story} is not in your synced stories. Sync its project first.
                </Notice>
              )}
              <StoryText story={story} />
              <Tabs
                label="Section"
                options={SECTIONS}
                value={section}
                onChange={(next) => go({ site, story: story.key, section: next })}
              />
              <Section
                key={`${site}-${story.key}-${section}`}
                {...{ section, story, site, user, connections }}
                linked={place.story === story.key ? place.run : undefined}
                onRun={(run) => go({ site, story: story.key, section: "runs", run })}
              />
            </>
          )}
        </div>
      </main>
    </div>
  );
}

function Section({ section, story, site, user, connections, linked, onRun }) {
  if (section === "runs") return <Runs {...{ story, site, user, connections, linked, onRun }} />;
  if (section === "cases") return <TestCases story={story} site={site} />;
  return <Drafts {...{ story, site, connections }} />;
}

function Sync({ sites, site, onSite, onSynced }) {
  const [project, setProject] = useState("KAN");
  const [done, setDone] = useState(null);
  const { busy, error, act } = useAction();
  const submit = async (event) => {
    event.preventDefault();
    setDone(null);
    const result = await act("sync", () => api.sync(project.trim(), site));
    if (result) {
      setDone(`Synced ${result.imported} ${result.imported === 1 ? "story" : "stories"}.`);
      onSynced();
    }
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label="Jira site">
        {(props) => (
          <select {...props} value={site} onChange={(event) => onSite(event.target.value)}>
            {sites.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name || item.url}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Project key">
        {(props) => (
          <input {...props} value={project} maxLength={50} onChange={(e) => setProject(e.target.value)} />
        )}
      </Field>
      <Button
        type="submit"
        className="w-full"
        disabled={!project.trim() || !site}
        busy={busy && "Reading Jira…"}
      >
        Sync stories from Jira
      </Button>
      <Problem error={error} />
      {done && <Notice tone="good">{done}</Notice>}
    </form>
  );
}

function StoryList({ stories, chosen, onOpen }) {
  return (
    <>
      <div className="md:hidden">
        <Field label="User story">
          {(props) => (
            <select {...props} value={chosen} onChange={(event) => onOpen(event.target.value)}>
              {stories.map((story) => (
                <option key={story.key} value={story.key}>
                  {story.key}: {story.title}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <nav aria-label="User stories" className="hidden md:block">
        <h2 className="mb-1 px-3 text-sm font-semibold text-muted">
          {stories.length} {stories.length === 1 ? "story" : "stories"}
        </h2>
        <ul>
          {stories.map((story) => (
            <li key={story.key}>
              <button
                type="button"
                aria-current={story.key === chosen || undefined}
                onClick={() => onOpen(story.key)}
                className="w-full rounded-md px-3 py-2 text-left hover:bg-canvas aria-[current]:bg-accent-soft"
              >
                <span className="block font-mono text-[13px] text-accent">{story.key}</span>
                <span className="block text-[15px]/snug">{story.title || "Untitled story"}</span>
              </button>
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}

function StoryText({ story }) {
  const facts = [
    ["Priority", story.priority],
    ["Story points", story.story_points],
    ["Jira status", story.status],
  ].filter(([, value]) => value !== null && value !== "");
  return (
    <article className="space-y-4">
      <header>
        <p className="font-mono text-sm text-accent">{story.key}</p>
        <h1 className="text-2xl/tight font-bold tracking-tight text-balance sm:text-3xl/tight">
          {story.title || "Untitled story"}
        </h1>
        {facts.length > 0 && (
          <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[15px]">
            {facts.map(([name, value]) => (
              <div key={name} className="flex gap-1.5">
                <dt className="text-muted">{name}</dt>
                <dd className="font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
        )}
      </header>
      <p className="max-w-prose whitespace-pre-line">
        {story.description || "No description provided."}
      </p>
      <section>
        <h2 className="mb-2 text-lg font-bold">Acceptance criteria</h2>
        {story.acceptance_criteria.length === 0 ? (
          <Notice tone="warn">
            This story has no acceptance criteria. Add them in Jira and sync again.
          </Notice>
        ) : (
          <ol className="max-w-prose list-decimal space-y-1.5 pl-6 marker:font-semibold marker:text-muted">
            {story.acceptance_criteria.map((criterion, index) => (
              <li key={index}>{criterion}</li>
            ))}
          </ol>
        )}
      </section>
    </article>
  );
}
