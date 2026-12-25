import { tokens } from "./python.js";

const NAME = /[A-Za-z_]\w*/g;
const plain = (source) => tokens(source).flatMap(([kind, text]) => (kind ? [] : (text.match(NAME) ?? [])));
/** Changes names in Python code, but not inside strings and comments. */
const change = (source, names) =>
  tokens(source)
    .map(([kind, text]) => (kind ? text : text.replace(NAME, (word) => names.get(word) ?? word)))
    .join("");

function read(signature) {
  const match = /^\s*def\s+([A-Za-z_]\w*)\s*\(([^()]*)\)\s*(->[^:\n]+)?:?\s*$/.exec(signature);
  if (!match) return null;
  const [, name, inside, result = ""] = match;
  const inputs = inside.split(",").map((part) => part.trim()).filter(Boolean);
  return {
    name,
    inputs: inputs.map((input) => input.split(/[:=]/)[0].trim()),
    line: `def ${name}(${inputs.join(", ")})${result && ` ${result.trim()}`}:`,
  };
}

/** The sample's files and failure with the function and input names of `signature`, as a model would write them. */
export function renamed({ skeleton, files, failure }, signature) {
  const old = read(skeleton);
  const next = read(signature);
  if (!next) throw new Error(`Write one function, for example ${skeleton}`);
  if (next.inputs.length !== old.inputs.length)
    throw new Error(
      `This sample needs exactly ${old.inputs.length} input${old.inputs.length === 1 ? "" : "s"}, as in ${skeleton} You can change the names.`,
    );
  const inCode = new Map([[old.name, next.name], ...old.inputs.map((input, index) => [input, next.inputs[index]])]);
  const inTests = new Map([[old.name, next.name]]);
  const taken = (sources, names) => sources.flatMap(plain).filter((word) => !names.has(word));
  const used = new Set([
    ...taken([files.code, files.buggy], inCode),
    ...taken([files.tests], inTests).filter((word) => word === next.name),
  ]);
  const wanted = [...inCode.values()];
  const wrong = wanted.find(
    (word, index) => used.has(word) || wanted.indexOf(word) !== index || !/^[A-Za-z_]\w*$/.test(word) || tokens(word)[0][0],
  );
  if (wrong !== undefined) throw new Error(`The name "${wrong}" cannot be used here. Choose another one.`);

  const code = (source) => change(source, inCode).replace(/^def .*$/m, () => next.line);
  const text = (value) => value.replace(new RegExp(`\\b${old.name}\\b`, "g"), next.name);
  return {
    files: { tests: change(files.tests, inTests), buggy: code(files.buggy), code: code(files.code) },
    failure: { ...failure, message: text(failure.message), traceback: text(failure.traceback) },
  };
}
