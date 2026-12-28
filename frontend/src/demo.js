// The demo: the same functions as `api`, answered from sample data in this browser tab.
// It is loaded only at /?demo=1, and the page always says that it is a demo.
// It starts with an empty database and keeps everything in memory, so a reload starts it again.
import SAMPLES from "./demoStories.js";
import { ApiError } from "./errors.js";
import { PARTS } from "./parts.js";
import { renamed } from "./rename.js";

const SITE = "demo";
const ME = { id: 1, name: "Demo expert" };
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const copy = (value) => structuredClone(value);
const fail = (message, status = 409) => {
  throw new ApiError(message, status);
};

// An address that points into the last demo leads nowhere now.
window.history.replaceState(null, "", "/?demo=1");

const stories = []; // empty until they are synced
let signedIn = false;
let known = false; // signed in at least once, so the database has this user
const sample = (key) => SAMPLES.find((item) => item.story.key === key);
const contents = new Map(); // artifact id -> { info, content }
const runs = [];
const drafts = [];
let nextId = 1;

const people = [
  { id: 1, name: ME.name, email: "expert@example.com", role: "admin", jira_site_id: SITE },
  { id: 2, name: "Sample team lead", email: "lead@example.com", role: "team_lead", jira_site_id: SITE },
];
const user = { ...people[0], jira_sites: [{ id: SITE, name: "Sample shop", url: "https://example.com" }] };
let connections = {
  ...Object.fromEntries(
    ["model_a", "model_b", "reviewer", "triage"].flatMap((part) => [[`${part}_ready`, true], [`${part}_saved`, true]]),
  ),
  parts: ["Test generator (Models A and B)", "Code generator (Models A and B)", "Reviewer (Model C)", "Sandbox", "Triage (Model D)"].map(
    (name) => ({ name, connected: true }),
  ),
};
let config = {
  threshold: 0.75,
  pass_runs: 3,
  max_reruns: 2,
  max_heals_default: 3,
  heal_rules: {
    by_points: [
      { max_points: 1, heals: 1 },
      { max_points: 3, heals: 2 },
      { max_points: 5, heals: 3 },
    ],
    large_stories: 4,
    priority_caps: [
      { priority: "highest", heals: 2 },
      { priority: "high", heals: 3 },
    ],
  },
  models: {
    model_a: "Qwen2.5-Coder-7B-Instruct",
    model_b: "granite-4.2-3b",
    reviewer: "Phi-4-mini-instruct",
    triage: "ModernBERT-base",
  },
};

/** The sample files with the names that were typed. */
function written(key, signature) {
  try {
    return renamed(sample(key), signature);
  } catch (error) {
    return fail(error.message, 400);
  }
}

// ---- the steps of a run ------------------------------------------------- //
function newRun(key, skeleton) {
  return {
    run_id: `demo-${nextId++}`,
    site_id: SITE,
    story_key: key,
    interface_skeleton: skeleton,
    started_by: ME,
    status: "generating",
    heals_used: 0,
    max_heals: sample(key).maxHeals,
    healed_tracks: [],
    tests: null,
    code: null,
    scores: [],
    run_results: [],
    triage_results: [],
    candidates: [],
    events: [],
    attempts: [],
    escalation_reason: null,
    decisions: [],
    artifact_ids: [],
    jira_comment: null,
    created_at: new Date().toISOString(),
  };
}

const note = (run, stage, event) => run.events.push({ timestamp: new Date().toISOString(), stage, ...event });
const become = (run, status) => {
  run.status = status;
  note(run, "status", { detail: status });
};

const begin = (run, tracks) => {
  become(run, "generating");
  run.attempts.push({ number: run.attempts.length + 1, tracks, scores: [], run_numbers: [], triage: [], feedback: {} });
};

function review(run, codeKind) {
  const { files } = written(run.story_key, run.interface_skeleton);
  const attempt = run.attempts.at(-1);
  become(run, "reviewing");
  for (const track of attempt.tracks) {
    const best = track === "tests" ? 0.91 : codeKind === "buggy" ? 0.82 : 0.94;
    const version = 1 + run.candidates.filter((item) => item.track === track && item.model === "A").length;
    const scores = [
      { track, model: "A", version, score: best, feedback: "Covers every acceptance criterion." },
      { track, model: "B", version, score: best - 0.09, feedback: "Correct, but harder to read." },
    ];
    attempt.scores.push(...scores);
    run.scores.push(...scores);
    const content = track === "tests" ? files.tests : files[codeKind];
    for (const { model, score } of scores) {
      run.candidates.push({ story_key: run.story_key, track, model, version, content });
      note(run, "score", { track, model, version, detail: score.toFixed(2) });
    }
    run[track] = { story_key: run.story_key, track, model: "A", version, content };
    note(run, "selection", { track, model: "A", version, detail: `Selected at ${best.toFixed(2)}` });
  }
}

function execute(run, failure) {
  become(run, "running");
  for (let i = 0; i < config.pass_runs; i++) {
    const number = run.run_results.length + 1;
    run.attempts.at(-1).run_numbers.push(number);
    run.run_results.push({
      story_key: run.story_key,
      run_number: number,
      passed: !failure,
      environment_error: false,
      failures: failure ? [failure] : [],
    });
    note(run, "execution", { run_number: number, detail: failure ? "failed" : "passed" });
  }
}

const verdict = (failure, reason) => ({
  failure, category: "code_bug", reason, culprit_track: "code", confidence: 0.93, provisional: false,
});

function heal(run, feedback) {
  become(run, "healing");
  run.heals_used += Object.keys(feedback).length;
  run.healed_tracks.push(...Object.keys(feedback));
  run.attempts.at(-1).feedback = feedback;
}

function save(run) {
  const files = [
    ["tests", "test_solution.py", run.tests.content],
    ["code", "solution.py", run.code.content],
    ["log", "run.log", run.run_results.map((r) => `run ${r.run_number}: ${r.passed ? "passed" : "failed"}`).join("\n")],
  ];
  for (const [kind, file_name, content] of files) {
    const id = nextId++;
    contents.set(id, { info: { id, kind, file_name, created_at: new Date().toISOString() }, content });
    run.artifact_ids.push(id);
  }
}

function firstRound(run) {
  const { cause } = sample(run.story_key);
  const { failure } = written(run.story_key, run.interface_skeleton);
  return [
    () => review(run, "buggy"),
    () => execute(run, failure),
    () => {
      run.attempts.at(-1).triage.push({ test_name: failure.test_name, category: "code_bug", reason: cause });
      run.triage_results.push(verdict(failure, cause));
      note(run, "classification", { track: "code", detail: `Code bug: ${cause}` });
      heal(run, { code: cause });
    },
    () => begin(run, ["code"]),
    ...lastRound(run),
  ];
}

const lastRound = (run) => [
  () => review(run, "code"),
  () => execute(run),
  () => {
    save(run);
    become(run, "awaiting_approval");
  },
];

// ---- the guide ----------------------------------------------------------- //
// A run stops before each step until the guide's button is pressed, so that nobody misses one.
const turns = new Map(); // run id -> goes on with that run
const listeners = new Set();
let version = 0;
const changed = () => {
  version++;
  listeners.forEach((listener) => listener());
};
async function follow(run, steps) {
  for (const step of steps) {
    await new Promise((resolve) => {
      turns.set(run.run_id, resolve);
      changed();
    });
    step();
    changed();
  }
}

const count = (number, one, many = `${one}s`) => number > 0 && `${number} ${number === 1 ? one : many}`;
const tour = {
  subscribe: (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  version: () => version,
  sample,
  run: (key, id) => {
    const own = runs.filter((run) => run.story_key === key);
    return own.find((run) => run.run_id === id) ?? own[0];
  },
  waiting: (id) => turns.has(id),
  next: (id) => {
    const go = turns.get(id);
    turns.delete(id);
    changed();
    go?.();
  },
  saved: () =>
    [
      count(known ? 1 : 0, "user"),
      count(stories.length, "story", "stories"),
      count(drafts.length, "draft"),
      count(runs.length, "run"),
      count(runs.reduce((sum, run) => sum + run.run_results.length, 0), "test result"),
      count(contents.size, "file"),
    ]
      .filter(Boolean)
      .join(", ") || "nothing yet",
};

const findDraft = (id) => drafts.find((draft) => draft.id === id) ?? fail("Draft not found.", 404);
/** Model A makes the mistake of the sample in its first code, so there is something to find. */
const isWrong = ({ story_key, track, interface_skeleton, content }) =>
  track === "code" && content === written(story_key, interface_skeleton).files.buggy;

const findRun = (id) => runs.find((run) => run.run_id === id) ?? fail("Run not found.", 404);
const answer = async (value) => {
  await wait(220);
  return copy(value);
};

export const demo = {
  refreshMs: 300,
  project: "SHOP",
  tour,
  example: (key) => sample(key)?.skeleton ?? "",
  signIn: () => {
    signedIn = known = true;
    changed();
  },
  me: async () => (signedIn ? answer(user) : fail("Sign in first.", 401)),
  logout: async () => {
    signedIn = false;
    changed();
  },

  stories: () => answer(stories),
  sync: async (project) => {
    await wait(900);
    if (project.toUpperCase() !== "SHOP") fail("The sample shop has only one project: SHOP.", 404);
    stories.splice(0, stories.length, ...SAMPLES.map(({ story }) => story));
    changed();
    return { imported: stories.length };
  },
  testCases: async (key) => {
    await wait(700);
    return copy(sample(key).cases);
  },

  drafts: (key) => answer(drafts.filter((draft) => draft.story_key === key)),
  createDraft: async (key, _site, body) => {
    await wait(1800);
    const model = body.model ?? "B";
    const kind = model === "A" && body.track === "code" && !body.feedback ? "buggy" : body.track;
    const draft = {
      id: nextId++, story_key: key, track: body.track, model, content: written(key, body.interface_skeleton).files[kind],
      interface_skeleton: body.interface_skeleton, feedback: body.feedback ?? "",
      fixed_from: body.fix_draft_id ?? null, is_valid_python: true, created_at: new Date().toISOString(),
    };
    drafts.unshift(draft);
    changed();
    return copy(draft);
  },

  features: () => {
    const all = Object.fromEntries(Object.keys(PARTS).map((part) => [part, true]));
    const { sandbox: _, ...models } = all; // the sandbox has no address
    return answer({ use: all, connect: models });
  },
  score: async (key, _site, id) => {
    await wait(1200);
    const draft = findDraft(id);
    const wrong = isWrong(draft);
    return {
      story_key: key, track: draft.track, model: draft.model, version: 1, score: wrong ? 0.82 : 0.94,
      feedback: wrong ? "Follows most of the criteria. Check the limits again." : "Covers every acceptance criterion.",
    };
  },
  testDrafts: async (key, _site, codeId, testsId) => {
    await wait(1600);
    const [code, tests] = [findDraft(codeId), findDraft(testsId)];
    if (code.interface_skeleton !== tests.interface_skeleton)
      fail("These two files use different names, so the tests cannot find the function. Write both with the same interface.", 400);
    const wrong = isWrong(code);
    return Array.from({ length: config.pass_runs }, (_, index) => ({
      story_key: key, run_number: index + 1, passed: !wrong, environment_error: false,
      failures: wrong ? [copy(written(key, code.interface_skeleton).failure)] : [],
    }));
  },
  findCause: async (key, _site, _code, _tests, results) => {
    await wait(1200);
    return [verdict(results[0].failures[0], sample(key).cause)];
  },

  runs: (key) => answer(runs.filter((run) => run.story_key === key)),
  startRun: async (key, _site, skeleton) => {
    const open = ["generating", "reviewing", "running", "healing", "awaiting_approval"];
    if (!sample(key).files) fail("This story has no acceptance criteria.");
    if (runs.some((run) => run.story_key === key && open.includes(run.status)))
      fail("This story already has a run in progress or waiting for approval.");
    written(key, skeleton); // refuses names that cannot work
    const run = newRun(key, skeleton);
    begin(run, ["tests", "code"]);
    runs.unshift(run);
    follow(run, firstRound(run));
    return answer(run);
  },
  run: async (id) => answer(findRun(id)),
  decide: async (id, action, body) => {
    await wait(400);
    const run = findRun(id);
    const decision = { expert: ME, tracks: [], feedback: "", at: new Date().toISOString() };
    if (action === "approve") {
      run.decisions.push({ ...decision, action: "approved" });
      become(run, "passed");
    } else if (action === "take-over") {
      run.decisions.push({ ...decision, action: "taken_over" });
      become(run, "taken_over");
    } else if (action === "jira-comment") {
      run.jira_comment = { status: "posted", error: "", at: decision.at };
    } else {
      const { tracks, feedback } = body;
      run.decisions.push({ ...decision, action: "rejected", tracks, feedback });
      if (run.heals_used + tracks.length > run.max_heals) {
        become(run, "escalated");
        run.escalation_reason = `No heals left (${run.heals_used} of ${run.max_heals} used).`;
      } else {
        heal(run, Object.fromEntries(tracks.map((track) => [track, feedback])));
        follow(run, [() => begin(run, tracks), ...lastRound(run)]);
      }
    }
    changed();
    return copy(run);
  },
  files: async (id) => answer(findRun(id).artifact_ids.map((file) => contents.get(file).info)),
  file: async (_id, fileId) => answer(contents.get(fileId).content),

  connections: () => answer(connections),
  connect: async (part) => {
    await wait(900);
    connections = { ...connections, [`${part}_ready`]: true, [`${part}_saved`]: true };
  },
  disconnect: async (part) => {
    connections = { ...connections, [`${part}_ready`]: false, [`${part}_saved`]: false };
  },
  users: () => answer(people),
  setRole: async (id, role) => {
    people.find((person) => person.id === id).role = role;
  },
  config: () => answer(config),
  updateConfig: async (next) => {
    await wait(400);
    config = { ...config, ...next };
    return copy(config);
  },
};
