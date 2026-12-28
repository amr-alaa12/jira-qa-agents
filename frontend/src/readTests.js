import { tokens } from "./python.js";

// What one level of brackets may hold in a check, besides a plain value.
const OPERATORS = /\s(?:==|!=|is not|is|not in|in|and|or|if)\s|<=|>=|<|>/g;

/** The same text with strings and comments blanked, so that only real Python is left. Same length. */
const mask = (source) =>
  tokens(source)
    .map(([kind, text]) =>
      kind === "string" ? "_".repeat(text.length) : kind === "comment" ? " ".repeat(text.length) : text,
    )
    .join("");

/** Blanks everything inside brackets too. Same length. */
function outside(text) {
  let depth = 0;
  return [...mask(text)]
    .map((char) => {
      if (")]}".includes(char)) depth -= 1;
      const shown = depth > 0 ? "_" : char;
      if ("([{".includes(char)) depth += 1;
      return shown;
    })
    .join("");
}

/** Splits a file into statements. One statement can cover several lines. */
function statements(source) {
  const clean = mask(source);
  const found = [];
  let depth = 0;
  let start = 0;
  for (let at = 0; at <= clean.length; at += 1) {
    const char = clean[at] ?? "\n";
    if ("([{".includes(char)) depth += 1;
    else if (")]}".includes(char)) depth -= 1;
    else if (char === "\n" && (depth <= 0 || at === clean.length)) {
      if (clean.slice(start, at).trim()) {
        const line = source.slice(start, start + clean.slice(start, at).trimEnd().length);
        const indent = line.search(/\S/);
        found.push({ indent, text: line.trim().replaceAll("\n" + " ".repeat(indent), "\n") });
      }
      start = at + 1;
    }
  }
  return found;
}

function readCheck(text) {
  let check = text.replace(/^assert\s*/, "");
  const message = outside(check).indexOf(",");
  if (message >= 0) check = check.slice(0, message).trim();
  const operators = [...outside(check).matchAll(OPERATORS)];
  if (operators.length === 0) {
    const negated = /^not\s+/.test(check);
    return { input: check.replace(/^not\s+/, ""), expected: negated ? "A false value" : "A true value" };
  }
  const [{ 0: operator, index }] = operators;
  if (operators.length > 1 || !["==", "is"].includes(operator.trim())) return { input: "", expected: check };
  const left = check.slice(0, index).trim();
  const right = check.slice(index + operator.length).trim();
  return right.includes("(") && !left.includes("(")
    ? { input: right, expected: left }
    : { input: left, expected: right };
}

function readValues(decorator) {
  const values = decorator.match(/^@pytest\.mark\.parametrize\(\s*(["'])(.+?)\1\s*,\s*([\s\S]*?),?\s*\)$/);
  return values ? `${values[2]}: each of ${values[3]}` : null;
}

const title = (name) => {
  const words = name.replace(/^test_*/, "").replaceAll("_", " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : name;
};

/** Reads a pytest file as test cases: [{ title, checks: [{ input, expected }] }]. It only rewrites what
 * the file says. A test that it cannot read has no checks. */
export function readTests(source) {
  const tests = [];
  let test = null;
  let decorators = [];
  for (const { indent, text } of statements(source)) {
    if (test && indent <= test.indent) test = null;
    if (!test) {
      if (text.startsWith("@")) {
        decorators.push(text);
        continue;
      }
      const name = text.match(/^(?:async\s+)?def\s+(test\w*)/)?.[1];
      if (name) {
        test = { indent, title: title(name), checks: [], before: decorators.map(readValues).filter(Boolean) };
        tests.push(test);
      }
      decorators = [];
      continue;
    }
    if (test.raises && indent <= test.raises.indent) test.raises = null;
    const raised = text.match(/^with\s+pytest\.raises\(\s*([\w.]+|\([^)]*\))/)?.[1];
    if (raised) {
      test.raises = { indent, check: { input: test.before.join("\n"), expected: `Raises ${raised}` } };
      test.before = [];
      test.checks.push(test.raises.check);
    } else if (test.raises) {
      test.raises.check.input = [test.raises.check.input, text].filter(Boolean).join("\n");
    } else if (/^assert\b/.test(text)) {
      const check = readCheck(text);
      test.checks.push({ ...check, input: [...test.before, check.input].filter(Boolean).join("\n") });
      test.before = [];
    } else if (/^[rRuU]?["']/.test(text)) {
      if (!test.checks.length) test.title = text.replace(/^[rRuU]?["']+|["']+$/g, "").trim() || test.title;
    } else {
      test.before.push(text);
    }
  }
  return tests.map(({ title, checks }) => ({ title, checks }));
}
