import { useState } from "react";
import { api } from "./api.js";
import { download } from "./format.js";
import { useAction } from "./hooks.js";
import { Button, Notice, Problem } from "./ui.jsx";

export default function TestCases({ story, site }) {
  const [cases, setCases] = useState(null);
  const { busy, error, act } = useAction();
  const generate = async () => {
    const result = await act("generate", () => api.testCases(story.key, site));
    if (result) setCases(result);
  };
  return (
    <div className="space-y-5">
      <p className="text-muted">
        Created from each criterion's predicted category, without a language model.
      </p>
      <div className="flex flex-wrap gap-3">
        <Button
          variant="primary"
          disabled={!story.acceptance_criteria.length}
          busy={busy && "Generating…"}
          onClick={generate}
        >
          Generate test cases
        </Button>
        {cases && (
          <Button
            onClick={() =>
              download(`${story.key}_test_cases.json`, JSON.stringify(cases, null, 2), "application/json")
            }
          >
            Download as JSON
          </Button>
        )}
      </div>
      <Problem error={error} />
      {!cases && !error && <Notice>No test cases yet.</Notice>}
      {cases && (
        <>
          <h2 className="text-lg font-bold">{cases.length} test cases</h2>
          <div className="divide-y divide-line rounded-md border border-line bg-white">
            {cases.map((item) => (
              <Case key={item.id} item={item} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

const Case = ({ item }) => (
  <details className="group">
    <summary className="flex flex-wrap items-baseline gap-x-3 px-4 py-3 hover:bg-canvas">
      <span className="font-mono text-[13px] text-accent">{item.id}</span>
      <span className="min-w-0 flex-1 basis-60 font-semibold">{item.title}</span>
      <span className="text-sm text-muted">{item.type}</span>
    </summary>
    <div className="grid gap-4 px-4 pt-1 pb-5 sm:grid-cols-2">
      <Part title="Input">{item.input || "Not provided"}</Part>
      <Part title="Expected output">{item.expected || "Not provided"}</Part>
      <div className="sm:col-span-2">
        <h3 className="text-sm font-semibold text-muted">Steps</h3>
        <ol className="list-decimal pl-5">
          {(item.steps ?? []).map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
      </div>
    </div>
  </details>
);

const Part = ({ title, children }) => (
  <div>
    <h3 className="text-sm font-semibold text-muted">{title}</h3>
    <p className="break-words whitespace-pre-line">{children}</p>
  </div>
);
