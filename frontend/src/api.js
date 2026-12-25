// The only way to stories, drafts and runs: the backend, on the same address.
// The browser sends the sign-in cookie by itself.

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

// FastAPI describes invalid input as a list with one entry per problem.
function readable(detail, status) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const problems = detail.map((item) => String(item.msg ?? "").replace("Value error, ", ""));
    return `Invalid input. ${[...new Set(problems)].join(" ")}`;
  }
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
  if (response.status === 401) window.dispatchEvent(new Event("signed-out"));
  throw new ApiError(readable(answer?.detail, response.status), response.status);
}

const call = async (...args) => (await send(...args)).json();
const story = (key, rest) => `/stories/${encodeURIComponent(key)}/${rest}`;
const run = (id, rest = "") => `/runs/${encodeURIComponent(id)}${rest}`;

export const api = {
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
  connectModelB: (url, key) =>
    send("PUT", "/connections/model-b", { body: { url, api_key: key } }),
  disconnectModelB: () => send("DELETE", "/connections/model-b"),

  users: () => call("GET", "/users"),
  setRole: (id, role) => call("PUT", `/users/${id}/role`, { body: { role } }),

  config: () => call("GET", "/config"),
  updateConfig: (config) => call("PUT", "/config", { body: config }),
};
