import { useEffect, useSyncExternalStore } from "react";
import { api } from "./api.js";
import { calm } from "./theme.js";

const STEPS = 10;

/** The steps of one run. `run` is null when the story has none yet. */
function runStep(run, sample) {
  const again = run.attempts.length > 1;
  const { tracks } = run.attempts.at(-1);
  const decision = run.decisions.at(-1);
  const passed = run.run_results.at(-1)?.passed;
  switch (run.status) {
    case "generating":
      return again
        ? tracks.length > 1
          ? [9, "Both sides will be written again", "The AI gets the reason, so it knows what to fix."]
          : [9, `Only the ${tracks[0]} will be written again`, "The other side stays as it is. The AI gets the reason, so it knows what to fix."]
        : [5, "The AI writes the tests and the code", "Yellow is the tests, blue is the code. They are written separately from the same story, and neither sees the other. So if one side misreads the story, the other can catch it."];
    case "reviewing":
      return again
        ? [9, "The new version is scored", "It has to reach the minimum score again before it may be tested."]
        : [6, "Another AI scores each file", "Two AI models wrote each file. A third one compares them with the story, gives each a score and keeps the better one. The scores are under Review in the picture."];
    case "running":
      return passed
        ? [9, "The tests run again, and now they pass", "They run several times, because a test that only passes sometimes cannot be trusted."]
        : [7, "The tests run on the code, and one fails", `${sample.plain} The system does not know yet which side is wrong.`];
    case "healing":
      return decision?.action === "rejected"
        ? [9, "You sent it back", `Your reason goes to the AI, which will write the ${decision.tracks.join(" and the ")} again.`]
        : [8, "The cause is found: the code is wrong", `${sample.cause} The tests were right, so only the code will be repaired. One repair is called a heal, and this story may use ${run.max_heals}.`];
    case "awaiting_approval":
      return [10, "Now you decide", "All tests pass, but the AI may not finish a story alone. Look at the files and the attempts below, then press Approve. Or choose a side, say what is wrong and press Reject."];
    case "escalated":
      return [10, "No heals are left, so a person takes over", "The limit stops the AI from trying forever. Press Take over to finish the story by hand."];
    case "taken_over":
      return [10, "A person finishes this story", "The run is closed, and everything it tried stays saved. Choose another story to see a new run."];
    default:
      return [10, "The story is verified", "That was the whole path: a Jira story became tested code that a person approved. Post the result to Jira, or choose another story and start its run."];
  }
}

/** What to say now: [step, title, text, button]. */
function now({ user, page, stories, place, go, setPage }) {
  if (!user)
    return [1, "Sign in", "In the real app, Atlassian asks if this app may read your Jira stories. Then the app knows who you are and which stories you may see."];
  if (page === "settings")
    return [null, "Settings", "Here an administrator sees which parts are connected, sets how many heals (repairs) a story may use, and chooses who may approve.", ["Back to the stories", () => setPage("stories")]];
  if (!stories.length)
    return [2, "Bring in your stories", "The app is empty, because nothing was read from Jira yet. Press Sync stories from Jira to copy the stories of the project SHOP into the database."];

  const story = stories.find((item) => item.key === place.story) ?? stories[0];
  const run = api.tour.run(story.key, place.run);
  const openRuns = () => go({ site: place.site, story: story.key, section: "runs" });
  if (!story.acceptance_criteria.length)
    return [3, "This story cannot be checked", "Nobody wrote down what must be true, so there is nothing to test against. Choose another story."];
  if (place.section === "cases")
    return [null, "Test cases, the first prototype", "The team's earlier version. It fills in ready-made templates and uses no language model. A run does not need it.", ["Open Runs", openRuns]];
  if (place.section !== "runs" && !place.run)
    return place.section === "models"
      ? [null, "Models, one part at a time", "Here you can try each part yourself: write a file, score it, test it and find the cause of a failure. A run does all of this for you.", ["Open Runs", openRuns]]
      : [3, "Read the story", "This is one task from Jira. The acceptance criteria are the rules that the finished code must follow, and everything later is checked against them.", ["Continue to Runs", openRuns]];
  if (!run)
    return [4, "Start the run", "A run takes this story from text to approved code. The AI only needs the name of the function to write, so that the tests and the code fit together. It is filled in for you. Press Start a run."];

  const [step, title, text] = runStep(run, api.tour.sample(story.key));
  return [step, title, text, api.tour.waiting(run.run_id) && ["Next step", () => api.tour.next(run.run_id)], run];
}

/** The demo's guide: what is happening, why, and what is in the database by now. */
export default function Guide(props) {
  useSyncExternalStore(api.tour.subscribe, api.tour.version);
  const [step, title, text, button, run] = now(props);

  // The picture of the run is what the guide talks about, so keep it in view.
  const id = run?.run_id;
  const status = run?.status;
  useEffect(() => {
    if (!id) return;
    const timer = setInterval(() => {
      const picture = document.getElementById("run"); // not there while a new run is loading
      if (!picture) return;
      clearInterval(timer);
      picture.scrollIntoView({ behavior: calm() ? "auto" : "smooth" });
    }, 350);
    return () => clearInterval(timer);
  }, [id, status]);

  return (
    <aside aria-label="Guide" className="sticky bottom-0 z-20 border-t border-navy-line bg-navy text-white">
      <div aria-hidden="true" className="flex gap-1 px-4 pt-3 sm:px-6">
        {Array.from({ length: STEPS }, (_, index) => (
          <span
            key={index}
            className={`h-1 flex-1 rounded-full transition-colors duration-300 ${index < step ? "bg-yellow" : "bg-navy-line"}`}
          />
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-x-8 gap-y-3 px-4 pt-3 pb-4 sm:px-6">
        <div role="status" className="min-w-0 flex-1 basis-80">
          <div key={title} className="arrive">
            <p className="text-lg/snug font-bold">
              {step && <span className="font-medium text-navy-muted">Step {step} of {STEPS} </span>}
              {title}
            </p>
            <p className="mt-0.5 max-w-[75ch] text-[15px]/snug">{text}</p>
          </div>
          <p className="mt-1.5 text-sm text-navy-muted">In the database: {api.tour.saved()}</p>
        </div>
        {button && (
          <button
            type="button"
            onClick={button[1]}
            className="press min-h-12 rounded-full bg-yellow px-7 font-bold text-navy hover:bg-white max-sm:w-full"
          >
            {button[0]}
          </button>
        )}
      </div>
    </aside>
  );
}

/** Stands in for Atlassian's own page, which the demo cannot show. */
export const DemoSignIn = ({ onSignIn }) => (
  <main className="grid flex-1 place-items-center px-4 py-10">
    <div className="arrive w-full max-w-md space-y-4 rounded-2xl border border-line bg-surface p-6 sm:p-8">
      <h1 className="text-3xl/tight font-bold tracking-[-0.035em]">Sign in with your Jira account</h1>
      <p className="text-muted">
        The demo has no real account and asks for no password. You become the demo expert of a sample shop.
      </p>
      <button
        type="button"
        onClick={onSignIn}
        className="press min-h-12 w-full rounded-full bg-action px-7 font-semibold text-action-ink hover:bg-action-dark"
      >
        Sign in as the demo expert
      </button>
    </div>
  </main>
);
