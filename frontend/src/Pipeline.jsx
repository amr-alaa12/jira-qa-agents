import { motion } from "motion/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { calm } from "./theme.js";

// The way of one story: two separate lines, the tests and the code, that meet in the sandbox.
// Each place has the position of its circle and of its text.
const WIDE = {
  box: "0 0 960 250",
  places: {
    story: [48, 125, 48, 160, "middle"],
    "tests-write": [250, 55, 250, 90, "middle"],
    "tests-review": [440, 55, 440, 90, "middle"],
    "code-write": [250, 195, 250, 154, "middle"],
    "code-review": [440, 195, 440, 154, "middle"],
    sandbox: [630, 125, 645, 160, "start"],
    expert: [800, 125, 800, 160, "middle"],
    done: [920, 125, 920, 160, "middle"],
  },
  lines: {
    tests: "M48 125C130 125 120 55 200 55H500C580 55 560 125 630 125",
    code: "M48 125C130 125 120 195 200 195H500C580 195 560 125 630 125",
    expert: "M630 125H800",
    done: "M800 125H920",
  },
  back: {
    tests: "M630 125C630 40 600 14 550 14H300C262 14 250 28 250 55",
    code: "M630 125C630 210 600 236 550 236H300C262 236 250 222 250 195",
  },
  names: { tests: [345, 40], code: [345, 218] },
};
const TALL = {
  box: "0 0 340 620",
  places: {
    story: [170, 34, 196, 32, "start"],
    "tests-write": [70, 150, 92, 148, "start"],
    "tests-review": [70, 260, 92, 258, "start"],
    "code-write": [270, 150, 248, 148, "end"],
    "code-review": [270, 260, 248, 258, "end"],
    sandbox: [170, 390, 194, 414, "start"],
    expert: [170, 485, 196, 483, "start"],
    done: [170, 580, 196, 578, "start"],
  },
  lines: {
    tests: "M170 34C170 90 70 70 70 125V285C70 350 170 330 170 390",
    code: "M170 34C170 90 270 70 270 125V285C270 350 170 330 170 390",
    expert: "M170 390V485",
    done: "M170 485V580",
  },
  back: {
    tests: "M170 390C60 390 22 370 22 320V190C22 160 40 150 70 150",
    code: "M170 390C280 390 318 370 318 320V190C318 160 300 150 270 150",
  },
  names: { tests: [36, 122], code: [304, 122] },
};
// How much of a line is behind each place.
const REACH = { story: 0, write: 0.33, review: 0.64, end: 1 };
const DRAW = { duration: 0.7, ease: [0.77, 0, 0.175, 1] };
const NAMES = {
  story: "Jira story",
  write: "Write",
  review: "Review",
  sandbox: "Run the tests",
  expert: "Human expert",
  done: "Verified",
};
const PAINT = {
  rail: "var(--color-line)",
  empty: "var(--color-surface)",
  text: "var(--color-ink)",
  soft: "var(--color-muted)",
  tests: "var(--color-tests)",
  code: "var(--color-code)",
  good: "var(--color-good)",
  bad: "var(--color-bad)",
};

const WIDE_FROM = 620; // pixels; below it the text of the wide drawing gets too small to read

/** Follows the room that the drawing has, which on a tablet is much less than the window. */
function useWide() {
  const box = useRef(null);
  const [wide, setWide] = useState(true);
  useLayoutEffect(() => {
    const measure = () => setWide(box.current.clientWidth >= WIDE_FROM);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  return [box, wide];
}

/** What to draw for a run: how far each line is, where work happens, and what stopped. */
export function stage(run) {
  const { status } = run;
  const last = run.attempts.at(-1);
  // The reasons for a heal are saved in the attempt that failed.
  const healing = status === "healing" ? Object.keys(last?.feedback ?? {}) : [];
  const active = healing.length ? healing : (last?.tracks ?? ["tests", "code"]);
  const at = {};
  for (const track of ["tests", "code"]) {
    const works = active.includes(track);
    if (status === "generating") at[track] = works ? "write" : "review";
    else if (status === "healing") at[track] = works ? "write" : "review";
    else if (status === "reviewing") at[track] = "review";
    else at[track] = "end";
  }
  const ran = Boolean(last?.run_numbers.length);
  // A run can escalate before the sandbox, when a score stays too low.
  if (["escalated", "taken_over"].includes(status) && !ran) at.tests = at.code = "review";
  const failed = run.run_results.some(
    (result) => last?.run_numbers.includes(result.run_number) && !result.passed,
  );
  const stopped = status === "escalated" || status === "taken_over";
  return {
    at,
    busy: {
      generating: active.map((track) => `${track}-write`),
      healing: healing.map((track) => `${track}-write`),
      reviewing: active.map((track) => `${track}-review`),
      running: ["sandbox"],
      awaiting_approval: ["expert"],
    }[status] ?? [],
    back: healing,
    healed: run.healed_tracks,
    joined: ["awaiting_approval", "passed"].includes(status),
    done: status === "passed",
    stopped,
    wrong: [stopped && "expert", stopped && failed && "sandbox"],
    notes: notes(run),
  };
}

function notes(run) {
  const found = {};
  for (const track of ["tests", "code"]) {
    const scores = run.attempts.findLast((attempt) => attempt.tracks.includes(track) && attempt.scores.length)?.scores ?? [];
    const best = Math.max(...scores.filter((score) => score.track === track).map((score) => score.score));
    if (Number.isFinite(best)) found[`${track}-review`] = `Score ${best.toFixed(2)}`;
  }
  const numbers = run.attempts.at(-1)?.run_numbers ?? [];
  if (numbers.length) {
    const results = run.run_results.filter(
      (result) => numbers.includes(result.run_number) && !result.environment_error,
    );
    found.sandbox = results.length
      ? `${results.filter((result) => result.passed).length} of ${results.length} passed`
      : "Environment error";
  }
  if (run.status === "escalated") found.expert = "Needs a decision";
  if (run.status === "taken_over") found.expert = "Finishes by hand";
  if (run.status === "awaiting_approval") found.expert = "Reads the evidence";
  return found;
}

/** The pipeline. It is a picture of what the text beside it says, so `label` repeats that text. */
export default function Pipeline({ stage: now, label }) {
  const [frame, wide] = useWide();
  const { box, places, lines, back, names } = wide ? WIDE : TALL;
  const { at, busy, joined, done, stopped, wrong } = now;
  const passed = (place) => {
    const [track, step] = place.split("-");
    if (place === "story") return true;
    if (step) return REACH[at[track]] >= REACH[step];
    if (place === "sandbox") return at.tests === "end" && at.code === "end";
    if (place === "expert") return joined || stopped;
    return done;
  };
  const colour = (place) => {
    const track = place.split("-")[0];
    if (place === "story") return PAINT.soft;
    if (wrong.includes(place)) return PAINT.bad;
    return PAINT[track] && track !== place ? PAINT[track] : PAINT.good;
  };
  const size = wide ? 14 : 15;
  const wave = useWave(done);

  return (
    <div ref={frame}>
      <svg viewBox={box} role="img" aria-label={label} className={`mx-auto block h-auto w-full ${wide ? "" : "max-w-sm"}`}>
        <g fill="none" strokeWidth="5" strokeLinecap="round">
          {Object.entries(lines).map(([name, path]) => (
            <path key={name} d={path} stroke={PAINT.rail} />
          ))}
          {["tests", "code"].map((track) => (
            <motion.path
              key={track}
              d={lines[track]}
              stroke={PAINT[track]}
              initial={{ pathLength: 0 }}
              animate={{ pathLength: REACH[at[track]] }}
              transition={DRAW}
            />
          ))}
          {["expert", "done"].map((part) => {
            const reached = part === "expert" ? joined : done;
            return (
              <motion.path
                key={part}
                d={lines[part]}
                stroke={PAINT.good}
                initial={{ pathLength: 0, opacity: 0 }}
                animate={{ pathLength: reached ? 1 : 0, opacity: reached ? 1 : 0 }}
                transition={{ ...DRAW, opacity: { duration: 0.1 } }}
              />
            );
          })}
          {stopped && passed("sandbox") && (
            <motion.path
              d={lines.expert}
              stroke={PAINT.bad}
              strokeDasharray="1 11"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
            />
          )}
          {["tests", "code"].map((track) => {
            const works = now.back.includes(track);
            return (
              <motion.path
                key={track}
                d={back[track]}
                stroke={PAINT[track]}
                strokeWidth="3.5"
                className={works ? "flow" : undefined}
                strokeDasharray="2 10"
                initial={{ opacity: 0 }}
                animate={{ opacity: works ? 1 : now.healed.includes(track) ? 0.4 : 0 }}
                transition={{ duration: 0.25 }}
              />
            );
          })}
        </g>
        <Work now={now} lines={lines} back={back} />
        {wave && <Wave lines={lines} end={places.done} />}
        {["tests", "code"].map((track) => (
          <text
            key={track}
            x={names[track][0]}
            y={names[track][1]}
            textAnchor="middle"
            fontSize={size}
            fontWeight="700"
            fill={PAINT.text}
          >
            {track === "tests" ? "Tests" : "Code"}
          </text>
        ))}
        {Object.entries(places).map(([place, [x, y, textX, textY, anchor]]) => {
          const works = busy.includes(place);
          const reached = passed(place);
          const ink = colour(place);
          const note = now.notes[place];
          return (
            <g key={place}>
              {works && <circle cx={x} cy={y} r="16" fill={ink} className="halo" />}
              <circle
                cx={x}
                cy={y}
                r="13"
                strokeWidth="4"
                style={{
                  fill: reached && !works ? ink : PAINT.empty,
                  stroke: reached || works ? ink : PAINT.rail,
                  transition: `fill 250ms ease ${reached ? 350 : 0}ms, stroke 250ms ease ${reached ? 350 : 0}ms`,
                }}
              />
              {wrong.includes(place) ? (
                <path d={`M${x} ${y - 6}v7M${x} ${y + 6}v.1`} stroke={PAINT.empty} strokeWidth="3" strokeLinecap="round" />
              ) : (
                <motion.path
                  d={`M${x - 5} ${y + 0.5}l3.5 3.5 6.5-7`}
                  fill="none"
                  stroke={place.startsWith("tests") ? "#14213d" : PAINT.empty}
                  strokeWidth="2.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  initial={false}
                  animate={{ opacity: reached && !works ? 1 : 0 }}
                  transition={{ duration: 0.2, delay: reached ? 0.45 : 0 }}
                />
              )}
              <text x={textX} y={textY} textAnchor={anchor} fontSize={size} fontWeight="600" fill={PAINT.text}>
                {NAMES[place.split("-")[1] ?? place]}
                {note && (
                  <tspan x={textX} dy="17" fontSize={size - 1} fontWeight="400" fill={PAINT.soft}>
                    {note}
                  </tspan>
                )}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** Dots that travel along the part of the way where something is being done now. */
function Work({ now, lines, back }) {
  if (calm()) return null;
  const ways = now.busy.flatMap((place) => {
    const [track, step] = place.split("-");
    if (now.back.includes(track)) return [[back[track], 0, 1, PAINT[track]]];
    if (step === "write") return [[lines[track], REACH.story, REACH.write, PAINT[track]]];
    if (step === "review") return [[lines[track], REACH.write, REACH.review, PAINT[track]]];
    if (place === "sandbox")
      return ["tests", "code"].map((side) => [lines[side], REACH.review, REACH.end, PAINT[side]]);
    return [[lines.expert, 0, 1, PAINT.good]];
  });
  return ways.map(([path, from, to, ink]) =>
    [0, 1, 2].map((dot) => (
      <circle key={`${path}-${dot}`} r="6.5" fill={ink} stroke={PAINT.empty} strokeWidth="2.5">
        <animateMotion
          path={path}
          dur="1.8s"
          begin={`${dot * -0.6}s`}
          repeatCount="indefinite"
          calcMode="linear"
          keyPoints={`${from};${to}`}
          keyTimes="0;1"
        />
      </circle>
    )),
  );
}

/** True for a moment after a run becomes verified while someone is looking at it. */
function useWave(done) {
  const before = useRef(done);
  const [wave, setWave] = useState(false);
  useEffect(() => {
    const now = done && !before.current && !calm();
    before.current = done;
    if (!now) return;
    setWave(true);
    const timer = setTimeout(() => setWave(false), 2600);
    return () => clearTimeout(timer);
  }, [done]);
  return wave;
}

/** Verified: both inks turn green on their way to the end. */
const Wave = ({ lines, end: [x, y] }) => (
  <g fill="none" stroke={PAINT.good} strokeLinecap="round">
    {["tests", "code"].map((track) => (
      <motion.path
        key={track}
        d={lines[track]}
        strokeWidth="11"
        initial={{ pathLength: 0, opacity: 1 }}
        animate={{ pathLength: 1, opacity: [1, 1, 0] }}
        transition={{ pathLength: { duration: 0.8, ease: DRAW.ease }, opacity: { duration: 2.2, times: [0, 0.6, 1] } }}
      />
    ))}
    {[0, 0.15].map((delay) => (
      <motion.circle
        key={delay}
        cx={x}
        cy={y}
        strokeWidth="3"
        initial={{ r: 13, opacity: 0 }}
        animate={{ r: 38, opacity: [0, 0.9, 0] }}
        transition={{ duration: 0.9, delay: 1 + delay, ease: [0.23, 1, 0.32, 1] }}
      />
    ))}
  </g>
);
