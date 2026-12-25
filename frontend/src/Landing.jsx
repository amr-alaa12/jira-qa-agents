import { motion, useScroll, useTransform } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Causes from "./Causes.jsx";
import Ribbons from "./Ribbons.jsx";
import Stage from "./Stage.jsx";
import { calm } from "./theme.js";
import { Button, Problem } from "./ui.jsx";

const OUT = [0.23, 1, 0.32, 1];
const HEADLINE = ["Tests and code", "that check", "each other"];
const CHAPTERS = [
  ["It starts with a Jira story", "The acceptance criteria say what must be true. Everything that follows is checked against them."],
  ["Both sides are written apart", "One side writes the tests and the other writes the code. Neither sees the other's work, so a mistake in one can be caught by the other."],
  ["The better version stays", "Two models write each file. A third one scores both against the story and keeps the better one."],
  ["Then the two sides meet", "The tests run against the code, and one fails. A parcel of 2.5 kg should cost 50 EGP, but the code says 40."],
  ["Only the wrong side is repaired", "The failure gets a cause first. Here it is a bug in the code, so the tests stay as they are and only the code is written again."],
  ["A person has the last word", "When every run passes, a human expert reads the tests, the code and the scores. Then they approve the run or send it back."],
];

export const Brand = () => (
  <span className="flex items-center gap-2.5 text-lg font-bold tracking-tight whitespace-nowrap">
    <img src="/favicon.svg" alt="" className="size-8" />
    Jira QA Agents
  </span>
);

const SignIn = () => {
  const { origin, search } = window.location;
  return (
    <a
      href={api.loginUrl(search ? `${origin}/${search}` : origin)}
      className="press inline-flex min-h-13 items-center rounded-full bg-navy px-7 text-[17px] font-semibold text-white hover:bg-[#2a3b63]"
    >
      Sign in with Atlassian
    </a>
  );
};
const Demo = () => (
  <a
    href="/?demo=1"
    className="press inline-flex min-h-13 items-center rounded-full border-2 border-navy bg-white/70 px-7 text-[17px] font-semibold text-navy hover:bg-yellow"
  >
    Open the demo
  </a>
);

/** The first page: what the app does, told once from a story to an approved result. */
export default function Landing({ problem, onRetry }) {
  return (
    <div className="bg-white text-navy">
      <Hero problem={problem} onRetry={onRetry} />
      <Story />
      <Causes />
      <Closing />
    </div>
  );
}

function Hero({ problem, onRetry }) {
  const ref = useRef(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end start"] });
  const y = useTransform(scrollYProgress, [0, 1], calm() ? [0, 0] : [0, 140]);
  return (
    <header ref={ref} className="relative isolate flex min-h-dvh flex-col overflow-clip">
      <Ribbons className="absolute inset-0 -z-10 size-full" />
      <div className="mx-auto flex w-full max-w-[88rem] items-center justify-between px-5 py-5 sm:px-10 sm:py-7">
        <Brand />
        <a href="#how" className="press rounded-full px-4 py-2.5 font-semibold hover:bg-navy/6">
          How it works
        </a>
      </div>
      <motion.div style={{ y }} className="mx-auto w-full max-w-[88rem] px-5 pt-[7vh] pb-16 sm:px-10">
        <h1 className="text-[clamp(2.7rem,8.2vw,8rem)]/[0.96] font-bold tracking-[-0.045em] [font-stretch:118%]">
          {HEADLINE.map((line, index) => (
            <span key={line} className="-mb-[0.14em] block overflow-clip pb-[0.14em]">
              <motion.span
                className="block"
                initial={{ y: "110%" }}
                animate={{ y: 0 }}
                transition={{ duration: 0.9, ease: OUT, delay: [0, 0.09, 0.15][index] }}
              >
                {line}
              </motion.span>{" "}
            </span>
          ))}
        </h1>
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.6, delay: 0.45 }}
          className="mt-8 max-w-xl space-y-7"
        >
          <p className="text-lg/relaxed font-medium text-pretty sm:text-xl/relaxed">
            Pick a Jira story. You get its code and its unit tests, written separately, repaired when
            they disagree and approved by a person.
          </p>
          <div className="flex flex-wrap gap-3">
            <SignIn />
            <Demo />
          </div>
          {problem && (
            <div className="flex flex-wrap items-center gap-3">
              <Problem error={problem} />
              <Button onClick={onRetry}>Try again</Button>
            </div>
          )}
        </motion.div>
      </motion.div>
    </header>
  );
}

function Story() {
  const chapters = useRef([]);
  const [step, setStep] = useState(0);
  useEffect(() => {
    // The chapter that crosses the reading line decides what the stage shows.
    const phone = window.matchMedia("(max-width: 1023px)").matches;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries)
          if (entry.isIntersecting) setStep(chapters.current.indexOf(entry.target));
      },
      { rootMargin: phone ? "-80% 0px -20% 0px" : "-50% 0px -50% 0px" },
    );
    chapters.current.forEach((chapter) => observer.observe(chapter));
    return () => observer.disconnect();
  }, []);
  return (
    <section id="how" aria-label="How it works" className="relative mx-auto overflow-x-clip max-w-[88rem] px-5 sm:px-10 lg:grid lg:grid-cols-[minmax(0,5fr)_minmax(0,8fr)] lg:gap-16">
      <div className="sticky top-0 z-10 -mx-5 flex h-[60dvh] items-center bg-white px-5 sm:-mx-10 sm:px-10 lg:order-2 lg:mx-0 lg:h-dvh lg:px-0">
        <Stage step={step} />
      </div>
      <div className="lg:pb-[10vh]">
        {CHAPTERS.map(([title, text], index) => (
          <article
            key={title}
            ref={(element) => {
              chapters.current[index] = element;
            }}
            className="flex min-h-[72dvh] flex-col justify-start pt-6 lg:min-h-dvh lg:justify-center lg:pt-0"
          >
            <div
              className={`transition-opacity duration-300 ${index === step ? "" : "lg:opacity-25"}`}
            >
              <h2 className="text-[clamp(1.7rem,3.4vw,3.2rem)]/[1.04] font-bold tracking-[-0.035em] text-balance">
                {title}
              </h2>
              <p className="mt-4 max-w-md text-lg/relaxed text-pretty">{text}</p>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

const Closing = () => (
  <footer>
    <div className="relative isolate overflow-clip">
      <Ribbons joined className="absolute inset-0 -z-10 size-full" />
      <div className="mx-auto min-h-[88dvh] max-w-[88rem] px-5 pt-[14vh] pb-[30vh] sm:px-10">
        <h2 className="max-w-4xl text-[clamp(2.4rem,6.4vw,6rem)]/[0.98] font-bold tracking-[-0.045em] text-balance [font-stretch:118%]">
          Follow one story all the way through
        </h2>
        <p className="mt-6 max-w-md text-lg/relaxed font-medium text-pretty">
          The demo runs in your browser with sample stories. You start the run, and you decide
          whether to approve it.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Demo />
          <SignIn />
        </div>
      </div>
    </div>
    <div className="bg-navy text-white">
      <div className="mx-auto grid max-w-[88rem] gap-x-10 gap-y-3 px-5 py-8 text-[15px] sm:grid-cols-2 sm:px-10">
        <p className="max-w-prose">
          Graduation project 2026/2027, Faculty of Computer Science, Misr International University.
        </p>
        <p className="max-w-prose text-navy-muted sm:text-right">
          When you sign in, you only see stories that your own Jira account can open.
        </p>
      </div>
    </div>
  </footer>
);
