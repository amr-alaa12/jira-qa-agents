// The only way to stories, drafts and runs: the backend, on the same address.
// The browser sends the sign-in cookie by itself.

import { ApiError } from "./errors.js";
import { features, KNOWN } from "./parts.js";

// FastAPI describes invalid input as a list with one entry per problem.
function readable(detail, status) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const problems = detail.map((item) => String(item.msg ?? "").replace("Value error, ", ""));
    return `Invalid input. ${[...new Set(problems)].join(" ")}`;
  }
  if (status >= 500)
    return `The backend did not answer properly (status ${status}). Check that it is running, then try again.`;
  return `The backend answered with status ${status}.`;
}

async function send(method, path, { query, body } = {}) {
  const url = query ? `${path}?${new URLSearchParams(query)}` : path;
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Cannot reach the backend. Check your connection and try again.");
  }
  if (response.ok) return response;
  const answer = await response.json().catch(() => null);
  const error = new ApiError(readable(answer?.detail, response.status), response.status);
  if (response.status === 401) window.dispatchEvent(new CustomEvent("signed-out", { detail: error }));
  throw error;
}

async function call(...args) {
  const response = await send(...args);
  try {
    return await response.json();
  } catch {
    // For example a page of a proxy, or an API path that does not exist on this server.
    throw new ApiError("The backend sent an answer that this page cannot read.", response.status);
  }
}
const story = (key, rest) => `/stories/${encodeURIComponent(key)}/${rest}`;
const connection = (part) => `/connections/${part.replace("_", "-")}`;
const run = (id, rest = "") => `/runs/${encodeURIComponent(id)}${rest}`;

const backend = {
  refreshMs: 5000, // how often an open run is read again
  loginUrl: (returnTo) => `/auth/atlassian/login?${new URLSearchParams({ next: returnTo })}`,
  me: () => call("GET", "/auth/me"),
  logout: () => send("POST", "/auth/logout"),

  stories: (site) => call("GET", "/stories", { query: { site_id: site } }),
  sync: (project, site) =>
    call("POST", "/stories/sync", { body: { project_key: project, site_id: site } }),
  testCases: (key, site) => call("POST", story(key, "test-cases"), { query: { site_id: site } }),

  drafts: (key, site) => call("GET", story(key, "drafts"), { query: { site_id: site } }),
  createDraft: (key, site, body) =>
    call("POST", story(key, "drafts"), { query: { site_id: site }, body }),

  // One part of the pipeline on its own. `features` says which of them the backend has.
  features: async () => {
    const description = await call("GET", "/openapi.json").catch(() => null);
    return description?.paths ? features(description) : KNOWN;
  },
  score: (key, site, draft) =>
    call("POST", story(key, "score"), { query: { site_id: site }, body: { draft_id: draft } }),
  testDrafts: (key, site, code, tests) =>
    call("POST", story(key, "test-runs"), {
      query: { site_id: site },
      body: { code_draft_id: code, tests_draft_id: tests },
    }),
  findCause: (key, site, code, tests, results) =>
    call("POST", story(key, "triage"), {
      query: { site_id: site },
      body: { code_draft_id: code, tests_draft_id: tests, run_results: results },
    }),

  runs: (key, site) => call("GET", story(key, "runs"), { query: { site_id: site } }),
  startRun: (key, site, interfaceSkeleton) =>
    call("POST", story(key, "runs"), {
      query: { site_id: site },
      body: { interface_skeleton: interfaceSkeleton },
    }),
  run: (id) => call("GET", run(id)),
  // action: approve, reject, take-over or jira-comment
  decide: (id, action, body) => call("POST", run(id, `/${action}`), { body }),
  files: (id) => call("GET", run(id, "/artifacts")),
  file: async (id, fileId) => (await send("GET", run(id, `/artifacts/${fileId}`))).text(),

  connections: () => call("GET", "/connections"),
  // part: model_a, model_b, reviewer or triage
  connect: (part, url, key) => send("PUT", connection(part), { body: { url, api_key: key } }),
  disconnect: (part) => send("DELETE", connection(part)),

  users: () => call("GET", "/users"),
  setRole: (id, role) => call("PUT", `/users/${id}/role`, { body: { role } }),

  config: () => call("GET", "/config"),
  updateConfig: (config) => call("PUT", "/config", { body: config }),
};

// The demo answers the same calls from sample data, so every screen works in it unchanged.
export const isDemo = new URLSearchParams(window.location.search).has("demo");
export const api = isDemo ? (await import("./demo.js")).demo : backend;
