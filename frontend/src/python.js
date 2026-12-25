// Just enough of Python's grammar to colour a file: strings, comments, numbers and keywords.
const WORDS =
  "False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield";
const PATTERN = new RegExp(
  [
    String.raw`(?<string>[rbfRBF]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'))`,
    String.raw`(?<comment>#[^\n]*)`,
    String.raw`(?<keyword>\b(?:${WORDS})\b)`,
    String.raw`(?<number>\b\d[\d_]*(?:\.\d+)?\b)`,
  ].join("|"),
  "g",
);

/** Splits a file into [kind, text] pairs. Text without a colour has no kind. */
export function tokens(source) {
  const found = [];
  let end = 0;
  for (const match of source.matchAll(PATTERN)) {
    if (match.index > end) found.push([null, source.slice(end, match.index)]);
    const [kind] = Object.entries(match.groups).find(([, text]) => text !== undefined);
    found.push([kind, match[0]]);
    end = match.index + match[0].length;
  }
  if (end < source.length) found.push([null, source.slice(end)]);
  return found;
}
