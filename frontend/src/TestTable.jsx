import { readTests } from "./readTests.js";
import { Table } from "./ui.jsx";

const Code = ({ children }) => <span className="font-mono text-[13px] break-words">{children}</span>;

/** The tests of a pytest file as test cases for people to read. The file itself is what runs. */
export default function TestTable({ content }) {
  const tests = readTests(content);
  if (!tests.length) return null;
  const rows = tests.flatMap(({ title, checks }, index) =>
    (checks.length ? checks : [null]).map((check, part) => [
      part ? "" : index + 1,
      part ? "" : <span className="font-semibold">{title}</span>,
      check ? <Code>{check.input}</Code> : "See the file below",
      check ? <Code>{check.expected}</Code> : "",
    ]),
  );
  return (
    <section className="space-y-2">
      <h3 className="font-bold">
        {tests.length} test {tests.length === 1 ? "case" : "cases"}
      </h3>
      <p className="text-sm text-muted">Read from the file below, which is what runs.</p>
      <Table head={["#", "Test case", "Input", "Expected result"]} rows={rows} />
    </section>
  );
}
