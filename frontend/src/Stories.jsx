import { motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { useAction, useLoad, useRefresh } from "./hooks.js";
import Models from "./Models.jsx";
import Runs from "./Runs.jsx";
import TestCases from "./TestCases.jsx";
import { Button, Chevron, Field, Guard, Loading, Notice, Problem, Tabs } from "./ui.jsx";

export const SECTIONS = { runs: "Runs", models: "Models", cases: "Test cases (prototype)" };

export default function Stories({ user, place, go, onStories }) {
  const sites = user.jira_sites;
  const known = (id) => sites.some((site) => site.id === id);
  const site = [place.site, user.jira_site_id].find(known) ?? sites[0]?.id;
  const { data: stories, error, loading, reload } = useLoad(
    () => (site ? api.stories(site) : []),
    [site],
  );

  useEffect(() => onStories(stories ?? []), [stories, onStories]);

  const { data: connections, reload: ask } = useLoad(api.connections, []);
  const { data: features } = useLoad(api.features, []);
  useRefresh(ask, 60_000); // a part can be connected while this page is open
  const story = stories?.find((item) => item.key === place.story) ?? stories?.[0];
  const section = SECTIONS[place.section] ? place.section : "runs";
  const open = (key) => go({ site, story: key, section });

  return (
    <div className="flex flex-1 flex-col md:grid md:grid-cols-[20rem_minmax(0,1fr)]">
      <aside className="space-y-4 border-b border-line bg-surface p-4 md:sticky md:top-0 md:h-dvh md:overflow-y-auto md:border-r md:border-b-0">
        {stories?.length > 0 && <StoryList stories={stories} chosen={story.key} onOpen={open} />}
        {!loading && (
          <details open={!stories?.length} className="fold border-t border-line pt-3 first:border-0 first:pt-0">
            <summary className="flex min-h-10 items-center gap-2 rounded-lg px-3 font-semibold hover:bg-canvas">
              <Chevron />
              Sync from Jira
            </summary>
            <div className="px-3 pt-3 pb-1">
              <Sync key={site} sites={sites} site={site} project={story?.key.split("-")[0]} onSite={(id) => go({ site: id })} onSynced={reload} />
            </div>
          </details>
        )}
      </aside>
      <main className="min-w-0 px-4 py-6 sm:px-8 sm:py-8">
        <div className="mx-auto max-w-5xl space-y-6">
          <Problem error={error} />
          {loading && <Loading>Loading your stories</Loading>}
          {stories?.length === 0 && (
            <div className="arrive py-10">
              <h1 className="text-2xl font-bold tracking-tight">No stories yet</h1>
              <p className="mt-1 max-w-prose text-muted">
                Enter your Jira project key, then sync its stories. They appear here with their
                acceptance criteria.
              </p>
            </div>
          )}
          {story && (
            <>
              {place.story && place.story !== story.key && (
                <Notice tone="warn">
                  {place.story} is not in your synced stories. Sync its project first.
                </Notice>
              )}
              <StoryText key={story.key} story={story} />
              <Tabs
                label="Section"
                options={SECTIONS}
                value={section}
                onChange={(next) => go({ site, story: story.key, section: next })}
              />
              <Guard name={`${site}-${story.key}-${section}`}>
                <Section
                  key={`${site}-${story.key}-${section}`}
                  {...{ section, story, site, user, connections, features }}
                  linked={place.story === story.key ? place.run : undefined}
                  onRun={(run) => go({ site, story: story.key, section: "runs", run })}
                />
              </Guard>
            </>
          )}
        </div>
      </main>
    </div>
  );
}

function Section({ section, story, site, user, connections, features, linked, onRun }) {
  if (section === "runs") return <Runs {...{ story, site, user, connections, linked, onRun }} />;
  if (section === "cases") return <TestCases story={story} site={site} />;
  return <Models {...{ story, site, connections, features }} />;
}

function Sync({ sites, site, project: known, onSite, onSynced }) {
  const [project, setProject] = useState(known ?? api.project ?? "KAN");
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

const FILTER_FROM = 8; // with fewer stories you see them all at once

function StoryList({ stories: all, chosen, onOpen }) {
  const [text, setText] = useState("");
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const found = all.filter(({ key, title }) =>
    words.every((word) => `${key} ${title}`.toLowerCase().includes(word)),
  );
  return (
    <>
      {all.length >= FILTER_FROM && (
        <input
          type="search"
          aria-label="Find a story"
          placeholder="Find a story"
          className="control"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      )}
      <StoryLinks {...{ all, found, chosen, onOpen }} />
    </>
  );
}

function StoryLinks({ all, found: stories, chosen, onOpen }) {
  // A link or the quick menu can open a story that is far down the list.
  const current = useRef(null);
  useEffect(() => {
    const story = current.current;
    const list = story?.closest("aside");
    if (!list) return;
    const [mine, all] = [story.getBoundingClientRect(), list.getBoundingClientRect()];
    if (mine.top < all.top || mine.bottom > Math.min(all.bottom, window.innerHeight))
      list.scrollTop += mine.top - all.top - all.height / 3; // moves the list, not the page
  }, [chosen]);
  return (
    <>
      <div className="md:hidden">
        <Field label="User story">
          {(props) => (
            <select {...props} value={chosen} onChange={(event) => onOpen(event.target.value)}>
              {!stories.some((story) => story.key === chosen) && <option value={chosen}>{chosen}</option>}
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
          {stories.length < all.length && `${stories.length} of `}
          {all.length} {all.length === 1 ? "story" : "stories"}
        </h2>
        <ul>
          {stories.map((story) => (
            <li key={story.key}>
              <button
                type="button"
                ref={story.key === chosen ? current : undefined}
                aria-current={story.key === chosen || undefined}
                onClick={() => onOpen(story.key)}
                className="relative w-full rounded-xl px-3 py-2.5 text-left [content-visibility:auto] [contain-intrinsic-size:auto_60px] transition-colors duration-150 hover:bg-canvas aria-[current]:text-white"
              >
                {story.key === chosen && (
                  <motion.span
                    layoutId="story"
                    transition={{ duration: 0.2, ease: [0.77, 0, 0.175, 1] }}
                    className="absolute inset-0 rounded-xl bg-chosen"
                  />
                )}
                <span className="relative block text-[15px]/snug font-semibold break-words">{story.title || "Untitled story"}</span>
                <span className="relative block text-sm opacity-75">{story.key}</span>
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
  ].filter(([, value]) => value != null && value !== "");
  return (
    <article className="arrive space-y-5">
      <header>
        <p className="font-semibold text-muted">{story.key}</p>
        <h1 className="text-3xl/tight font-bold tracking-[-0.035em] text-balance break-words sm:text-5xl/[1.05]">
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
      <div className="grid grid-cols-[minmax(0,1fr)] gap-x-10 gap-y-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <p className="min-w-0 max-w-prose break-words whitespace-pre-line">
          {story.description || "No description provided."}
        </p>
        <section>
          <h2 className="mb-2 font-bold">Acceptance criteria</h2>
          {story.acceptance_criteria.length === 0 ? (
            <Notice tone="warn">
              This story has no acceptance criteria, so nothing can be checked. Add them in Jira and
              sync again.
            </Notice>
          ) : (
            <ol className="max-w-prose space-y-1.5">
              {story.acceptance_criteria.map((criterion, index) => (
                <li key={index} className="flex gap-3">
                  <span className="min-w-4 font-semibold text-muted">{index + 1}</span>
                  <span className="min-w-0 break-words whitespace-pre-line">{criterion}</span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </article>
  );
}
