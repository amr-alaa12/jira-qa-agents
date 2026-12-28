// The parts of the pipeline that a person can try on their own, in the order of a run.
export const PARTS = {
  model_a: {
    name: "Model A",
    job: "Model A, which the team trained, writes its own version of the code and of the tests. A run compares it with the version of Model B.",
  },
  model_b: {
    name: "Model B",
    job: "Model B, which the team trained, writes one file at a time. Use it to see what it writes for this story, or to have a file corrected.",
  },
  reviewer: {
    name: "Reviewer",
    label: "Reviewer (Model C)",
    job: "The Reviewer compares a file with the acceptance criteria and gives it a score from 0 to 1.",
  },
  sandbox: {
    name: "Sandbox",
    job: "The Sandbox runs one test file against one code file, several times and apart from everything else.",
  },
  triage: {
    name: "Triage",
    label: "Triage (Model D)",
    job: "Triage reads the failures and says which side is wrong: the tests, the code or neither.",
  },
};
export const partLabel = (id) => PARTS[id].label ?? PARTS[id].name;

/** The entry of this part in the list of parts that a run needs, as the backend names it. */
export const partOfRun = (connections, id) =>
  connections?.parts.find((part) => part.name === partLabel(id));

const anyName = (path) => path.replace(/\{[^}]+\}/g, "{}");

/**
 * Which features the backend has, read from its own description (openapi.json).
 * So a screen starts to work when its API exists, and no list has to be kept up to date here.
 */
export function features({ paths, components }) {
  const known = new Set(
    Object.entries(paths).flatMap(([path, methods]) =>
      Object.keys(methods).map((method) => `${method} ${anyName(path)}`),
    ),
  );
  const write = Object.entries(paths).find(([path]) => anyName(path) === "/stories/{}/drafts")?.[1].post;
  const body = write?.requestBody?.content["application/json"].schema;
  const fields = components?.schemas?.[body?.$ref?.split("/").at(-1)] ?? body;
  const connects = (slug) => known.has(`put /connections/${slug}`) || known.has("put /connections/{}");
  return {
    use: {
      model_a: Boolean(fields?.properties?.model),
      model_b: known.has("post /stories/{}/drafts"),
      reviewer: known.has("post /stories/{}/score"),
      sandbox: known.has("post /stories/{}/test-runs"),
      triage: known.has("post /stories/{}/triage"),
    },
    connect: {
      model_a: connects("model-a"),
      model_b: connects("model-b"),
      reviewer: connects("reviewer"),
      triage: connects("triage"),
    },
  };
}

/** What the backend had when these screens were made; used when it does not describe itself. */
export const KNOWN = {
  use: { model_a: true, model_b: true, reviewer: false, sandbox: false, triage: false },
  connect: { model_a: true, model_b: true, reviewer: false, triage: false },
};
