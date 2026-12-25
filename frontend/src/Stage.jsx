import { AnimatePresence, motion } from "motion/react";
import { tokens } from "./python.js";
import { useMedia } from "./theme.js";

const MOVE = { duration: 0.75, ease: [0.77, 0, 0.175, 1] };
const ENTER = { duration: 0.5, ease: [0.23, 1, 0.32, 1] };
const CRITERIA = [
  "A parcel of up to 1 kg costs 30 EGP.",
  "Every started kilogram above the first adds 10 EGP.",
  "A weight of zero or less is refused.",
];
const TESTS = [
  "def test_up_to_one_kilogram():",
  "    assert shipping_fee(1) == 30",
  "",
  "def test_a_started_kilogram():",
  "    assert shipping_fee(2.5) == 50",
];
const CODE = [
  "def shipping_fee(weight_kg):",
  "    if weight_kg <= 0:",
  "        raise ValueError(weight_kg)",
  "    extra = max(weight_kg - 1, 0)",
  "    return 30 + 10 * int(extra)",
];
const REPAIRED = "    return 30 + 10 * math.ceil(extra)";
const RESULTS = ["test_up_to_one_kilogram", "test_refuses_no_weight", "test_a_started_kilogram"];
const INK_BOX = {
  tests: "bg-yellow max-sm:-bottom-[calc(100%+1.75rem)] sm:-right-[calc(100%+3rem)]",
  code: "bg-blue max-sm:-top-[calc(100%+1.75rem)] sm:-left-[calc(100%+3rem)]",
};
const INKS = { keyword: "text-[#1257b8]", string: "text-[#23733a]", number: "text-[#8a5a00]" };

/** One story on its way: `step` 0 to 5 are the chapters beside it. */
export default function Stage({ step }) {
  const wide = useMedia("(min-width: 640px)");
  const met = step >= 3;
  // Each ink could cover both files. This is how much of it is still hidden, in percent.
  const hidden = step >= 5 ? 0 : met ? 36 : 51.5;
  const cover = (side) => {
    const sides = { tests: wide ? [0, hidden, 0, 0] : [0, 0, hidden, 0], code: wide ? [0, 0, 0, hidden] : [hidden, 0, 0, 0] };
    return `inset(${sides[side].map((part) => `${part}%`).join(" ")} round 16px)`;
  };
  const apart = step >= 1;
  return (
    <div aria-hidden="true" className="relative isolate mx-auto w-full max-w-3xl text-[11px] sm:text-[13px]">
      <motion.div
        initial={false}
        animate={wide ? { y: step === 0 ? 150 : 0, scale: step === 0 ? 1.1 : 1, opacity: 1 } : { opacity: step === 0 ? 1 : 0, y: step === 0 ? 110 : 60 }}
        transition={MOVE}
        className="relative z-10 rounded-2xl border-2 border-navy bg-white p-4 text-[15px] max-sm:absolute max-sm:inset-x-0 max-sm:top-0 sm:mb-9 sm:p-5"
      >
        <p className="font-bold">
          Shipping fee by parcel weight <span className="font-medium text-[#53617c]">SHOP-12</span>
        </p>
        <ol className="mt-2 space-y-1">
          {CRITERIA.map((text, index) => (
            <li key={text} className="relative flex gap-2.5">
              <span className="text-[#53617c]">{index + 1}</span>
              <span className="relative">
                {index === 1 && (
                  <motion.span
                    initial={false}
                    animate={{ scaleX: step === 3 || step === 4 ? 1 : 0 }}
                    transition={MOVE}
                    className="absolute -inset-x-1 inset-y-0 -z-10 origin-left bg-yellow"
                  />
                )}
                {text}
              </span>
            </li>
          ))}
        </ol>
      </motion.div>

      <div className="relative grid gap-5 sm:grid-cols-2 sm:gap-8">
        {[["tests", 1], ["code", -1]].map(([side, way], index) => (
          <motion.div
            key={side}
            initial={false}
            animate={{ opacity: apart ? 1 : 0, ...(apart ? { x: 0, y: 0 } : wide ? { x: -way * 60, y: 0 } : { x: 0, y: 40 }) }}
            transition={MOVE}
            className="relative mix-blend-multiply"
            style={{ gridArea: wide ? `1 / ${index + 1}` : `${index + 1} / 1` }}
          >
            <motion.div
              initial={false}
              animate={{ clipPath: cover(side) }}
              transition={MOVE}
              className={`absolute -inset-2 sm:-inset-4 ${INK_BOX[side]}`}
            />
          </motion.div>
        ))}
        <File name="test_solution.py" lines={TESTS} place="1 / 1" step={step} scores={[0.91, 0.82]} quiet={step === 4} from={-60} wide={wide} failing={step === 3 ? 4 : -1} />
        <File name="solution.py" lines={CODE} place={wide ? "1 / 2" : "2 / 1"} step={step} scores={step >= 4 ? [0.94, 0.85] : [0.82, 0.73]} from={60} wide={wide} failing={step === 3 ? 4 : -1} repaired={step >= 4} />
      </div>

      <div className="relative mt-5 min-h-24 sm:mt-10 sm:min-h-32">
        <AnimatePresence mode="popLayout" initial={false}>
          {met && (
            <motion.div
              key="results"
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ ...ENTER, delay: 0.45 }}
              className="flex flex-wrap items-end justify-between gap-x-8 gap-y-3"
            >
              <ul className="space-y-1 font-mono">
                {RESULTS.map((name, index) => (
                  <Result key={name} name={name} failed={index === 2 && step < 5} />
                ))}
              </ul>
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.p
                  key={step}
                  initial={{ opacity: 0, scale: step === 5 ? 1.25 : 1, rotate: 0 }}
                  animate={{ opacity: 1, scale: 1, rotate: step === 5 ? -4 : 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ ...ENTER, duration: 0.4, delay: 0.7 }}
                  className={`text-[15px] font-bold sm:text-lg ${
                    step === 5 ? "rounded-xl border-[3px] border-both px-4 py-2 text-[#23733a]" : step === 3 ? "text-[#b3213f]" : ""
                  }`}
                >
                  {["", "", "", "40, but 50 was expected", "Cause: a bug in the code", "Approved by a person"][step]}
                </motion.p>
              </AnimatePresence>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}

function File({ name, lines, place, step, scores, quiet, from, wide, failing, repaired }) {
  const written = step >= 1;
  return (
    <motion.div
      initial={false}
      animate={{ opacity: written ? 1 : 0, x: written || !wide ? 0 : from, y: written || wide ? 0 : 40 }}
      transition={MOVE}
      style={{ gridArea: place }}
      className="relative overflow-clip rounded-xl bg-white"
    >
      <div className="flex items-center justify-between gap-2 border-b border-[#d9e0ec] px-3 py-1.5 sm:px-4 sm:py-2.5">
        <span className="font-mono font-medium">{name}</span>
        <Scores show={step >= 2} scores={scores} />
      </div>
      <pre
        className={`py-2 font-mono leading-[1.55] sm:py-3.5 sm:leading-[1.85] transition-opacity duration-500 ${quiet ? "opacity-35" : ""}`}
      >
        {lines.map((line, index) => (
          <motion.span
            key={index}
            initial={false}
            animate={{ clipPath: written ? "inset(0 0% 0 0)" : "inset(0 100% 0 0)" }}
            transition={{ duration: 0.5, ease: ENTER.ease, delay: written ? 0.35 + index * 0.09 : 0 }}
            className={`relative block min-h-[1.55em] px-3 transition-colors duration-300 sm:px-4 ${
              index === failing ? "bg-[#fbdde3]" : repaired && index === lines.length - 1 ? "bg-[#d5efda]" : ""
            }`}
          >
            {repaired !== undefined && index === lines.length - 1 ? (
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span
                  key={String(repaired)}
                  initial={{ opacity: 0, y: "60%" }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: "-60%" }}
                  transition={{ ...ENTER, delay: repaired ? 0.4 : 0 }}
                  className="block"
                >
                  <Coloured line={repaired ? REPAIRED : line} />
                </motion.span>
              </AnimatePresence>
            ) : (
              <Coloured line={line} />
            )}
          </motion.span>
        ))}
      </pre>
    </motion.div>
  );
}

const Coloured = ({ line }) =>
  tokens(line).map(([kind, text], index) => (
    <span key={index} className={INKS[kind]}>
      {text}
    </span>
  ));

/** The scores of the two versions; the better one stays. */
const Scores = ({ show, scores }) => (
  <span className="flex gap-1.5">
    {scores.map((score, index) => (
      <motion.span
        key={index}
        initial={false}
        animate={{ opacity: show ? (index ? 0.45 : 1) : 0, y: show ? 0 : 8 }}
        transition={{ ...ENTER, delay: show ? 0.25 + index * 0.08 : 0 }}
        className={`rounded-md px-1.5 py-0.5 font-semibold tabular-nums ${index ? "line-through" : "bg-navy text-white"}`}
      >
        {score.toFixed(2)}
      </motion.span>
    ))}
  </span>
);

const Result = ({ name, failed }) => (
  <li className={`flex items-center gap-2 transition-colors duration-300 ${failed ? "text-[#b3213f]" : ""}`}>
    <svg viewBox="0 0 16 16" className="size-4 shrink-0">
      <circle cx="8" cy="8" r="8" className={`transition-[fill] duration-300 ${failed ? "fill-[#b3213f]" : "fill-both"}`} />
      <path d={failed ? "M5.5 5.5l5 5m0-5l-5 5" : "M4.5 8.3l2.4 2.4 4.6-5"} fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
    {name}
  </li>
);
