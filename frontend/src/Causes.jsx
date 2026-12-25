import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

const CAUSES = [
  {
    name: "Test case issue",
    sign: "The test asks for something that the story does not say.",
    answer: "Only the tests are written again.",
    moves: ["tests"],
  },
  {
    name: "Code bug",
    sign: "The code breaks one of the acceptance criteria.",
    answer: "Only the code is written again.",
    moves: ["code"],
  },
  {
    name: "Flaky",
    sign: "The same test passes and fails although nothing has changed.",
    answer: "The unstable side is written again. If nobody can tell which one it is, a person decides.",
    moves: ["tests", "code"],
  },
  {
    name: "Environment",
    sign: "The sandbox broke, not the work.",
    answer: "The tests are run again. Nothing is rewritten.",
    moves: [],
  },
];
const LEAVE = { duration: 1.5, times: [0, 0.35, 0.6, 1], ease: [0.77, 0, 0.175, 1] };

/** The four causes of a failure. The discs show which side goes back to be written again. */
export default function Causes() {
  const [chosen, setChosen] = useState(1);
  const { answer, moves } = CAUSES[chosen];
  return (
    <section className="bg-[#f2f5fa]">
      <div className="mx-auto grid max-w-[88rem] items-center gap-x-16 gap-y-12 px-5 py-20 sm:px-10 lg:grid-cols-2 lg:py-32">
        <div>
          <h2 className="max-w-xl text-[clamp(2rem,4.4vw,4rem)]/[1] font-bold tracking-[-0.04em] text-balance">
            No repair before the cause is known
          </h2>
          <p className="mt-5 max-w-lg text-lg/relaxed">
            Choose a kind of failure to see what happens to the two sides.
          </p>
          <div role="group" aria-label="Cause of the failure" className="mt-8">
            {CAUSES.map(({ name, sign }, index) => (
              <button
                key={name}
                type="button"
                aria-pressed={index === chosen}
                onClick={() => setChosen(index)}
                className="relative block w-full rounded-2xl px-5 py-4 text-left"
              >
                {index === chosen && (
                  <motion.span
                    layoutId="cause"
                    transition={{ type: "spring", duration: 0.45, bounce: 0.12 }}
                    className="absolute inset-0 rounded-2xl bg-white"
                  />
                )}
                <span className="relative block text-xl font-bold tracking-tight">{name}</span>
                <span className="relative mt-0.5 block text-[#53617c]">{sign}</span>
              </button>
            ))}
          </div>
        </div>

        <div>
          <div aria-hidden="true" className="relative isolate mx-auto aspect-[8/5] w-full max-w-2xl bg-[#f2f5fa]">
            {[["tests", "bg-yellow", "left-0", -1], ["code", "bg-blue", "right-0", 1]].map(([side, ink, edge, way]) => {
              const goes = moves.includes(side);
              const waits = chosen === 2 && side === "code" ? 0.75 : 0;
              return (
                <motion.div
                  key={side}
                  className={`absolute inset-y-0 aspect-square rounded-full mix-blend-multiply ${edge} ${ink}`}
                  initial={false}
                  animate={goes ? { x: [null, `${way * 9}%`, `${way * 9}%`, "0%"], scale: [null, 0.72, 0.72, 1] } : { x: "0%", scale: moves.length ? 1 : [null, 0.94, 0.94, 1] }}
                  transition={{ ...LEAVE, delay: waits }}
                />
              );
            })}
            <span className="absolute top-1/2 left-[14%] -translate-y-1/2 text-xl font-bold sm:text-2xl">Tests</span>
            <span className="absolute top-1/2 right-[14%] -translate-y-1/2 text-xl font-bold sm:text-2xl">Code</span>
          </div>
          <div aria-live="polite" className="mt-8 min-h-20 text-center">
            <AnimatePresence mode="popLayout" initial={false}>
              <motion.p
                key={chosen}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.25, ease: [0.23, 1, 0.32, 1] }}
                className="mx-auto max-w-md text-xl/snug font-semibold text-balance"
              >
                {answer}
              </motion.p>
            </AnimatePresence>
          </div>
        </div>
      </div>
    </section>
  );
}
