import { Link } from "react-router-dom";
import { Moon, Sun } from "lucide-react";
import { useTheme } from "@/lib/theme";
import { Button } from "@/components/ui/button";
import { EvidenceChip } from "@/components/domain";

const steps = [
  {
    title: "Understand",
    body: "Separates what you said from what it assumes, asks only what its tools can't answer, and remembers every answer.",
  },
  {
    title: "Investigate",
    body: "Reads logs, calls the API, queries the database read-only, and searches the code. Every finding becomes numbered evidence.",
  },
  {
    title: "Decide",
    body: "Classifies the issue as a bug, configuration, feature, enhancement or duplicate, cites the evidence, and revises when the facts change.",
  },
  {
    title: "Act, with approval",
    body: "Reproduces bugs with a failing test, tests fixes in an isolated sandbox, and drafts PRDs. Pull requests and sign-offs wait for the right person.",
  },
  {
    title: "Follow through",
    body: "Tracks owners, blockers and approvals, nudges when things stall, and asks the requester to confirm the outcome before closing.",
  },
];

const limits = [
  "It never merges code. A pull request opens only after an engineer approves the exact tested patch.",
  "Its database access is read-only. Patches run in an isolated workspace with no production credentials, and every test run reports the isolation it actually got.",
  "It cannot change a requirement stakeholders agreed on. Disagreements go to a product manager.",
  "Its confidence is self-reported and shown as uncalibrated. Evidence is what counts.",
];

function ExampleCase() {
  return (
    <figure className="rounded-xl border border-line bg-surface p-5">
      <figcaption className="mb-4 text-xs text-muted">Illustrative example, based on a documented CollectionOps defect</figcaption>
      <ol className="relative space-y-4 border-l border-line pl-5">
        <li>
          <span className="absolute -left-[5px] mt-1.5 size-2.5 rounded-full border-2 border-surface bg-muted" />
          <p className="text-xs text-muted">Riya, collections team lead</p>
          <p className="mt-1 text-[13px] leading-relaxed">The collection dashboard is showing incorrect numbers.</p>
        </li>
        <li className="text-xs text-muted">
          <span className="absolute -left-[4px] mt-1 size-2 rounded-full bg-teal" />
          Searched application logs: 5 reconciliation mismatches <EvidenceChip evidenceRef="E1" />
        </li>
        <li className="text-xs text-muted">
          <span className="absolute -left-[4px] mt-1 size-2 rounded-full bg-teal" />
          Queried transactions by status, read-only <EvidenceChip evidenceRef="E2" />
        </li>
        <li>
          <span className="absolute -left-[5px] mt-1.5 size-2.5 rounded-full border-2 border-surface bg-teal" />
          <p className="text-xs text-muted">ResolveIQ</p>
          <p className="mt-1 text-[13px] leading-relaxed">
            The dashboard total is higher than the ledger on every day I checked <EvidenceChip evidenceRef="E1" />, and
            the gap matches the reversed payments <EvidenceChip evidenceRef="E2" />. I've reproduced it with a failing
            test and I'm checking a fix in the sandbox now.
          </p>
        </li>
      </ol>
    </figure>
  );
}

export default function Landing() {
  const [theme, toggleTheme] = useTheme();
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <span className="flex items-center gap-2 font-semibold tracking-[-0.01em]">
          <img src="/favicon.svg" alt="" className="size-6" /> ResolveIQ
        </span>
        <div className="flex items-center gap-2">
          <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label="Toggle theme">
            {theme === "dark" ? <Sun /> : <Moon />}
          </Button>
          <Link to="/login"><Button tabIndex={-1}>Sign in</Button></Link>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-6 pb-20 pt-12 lg:grid-cols-[1.1fr_1fr] lg:pt-20">
          <div>
            <h1 className="max-w-xl text-[2.6rem] font-semibold leading-[1.08] tracking-[-0.025em] sm:text-5xl">
              From “the numbers look wrong” to a tested fix, a PRD, or a straight answer.
            </h1>
            <p className="mt-6 max-w-lg text-base leading-relaxed text-muted">
              ResolveIQ talks with whoever raised the problem, investigates with real tools, and moves each issue to
              the right outcome. Anything consequential waits for a person with the authority to approve it.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link to="/login"><Button variant="primary" size="lg" tabIndex={-1}>Open the demo workspace</Button></Link>
              <a href="#how"><Button size="lg" variant="ghost" tabIndex={-1}>How a case moves</Button></a>
            </div>
          </div>
          <ExampleCase />
        </section>

        <section id="how" className="border-y border-line bg-surface/50">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <h2 className="text-xl font-semibold tracking-[-0.01em]">How a case moves</h2>
            <ol className="mt-8 grid gap-x-8 gap-y-8 sm:grid-cols-2 lg:grid-cols-5">
              {steps.map((s, i) => (
                <li key={s.title}>
                  <span className="font-mono text-xs text-teal">{i + 1}</span>
                  <h3 className="mt-2 text-sm font-semibold">{s.title}</h3>
                  <p className="mt-2 text-[13px] leading-relaxed text-muted">{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto grid max-w-6xl gap-10 px-6 py-16 lg:grid-cols-[1fr_1.4fr]">
          <div>
            <h2 className="text-xl font-semibold tracking-[-0.01em]">What it will not do</h2>
            <p className="mt-3 max-w-sm text-[13px] leading-relaxed text-muted">
              The model proposes. Rules in the backend decide what actually happens, and every decision is logged.
            </p>
          </div>
          <ul className="divide-y divide-line border-y border-line">
            {limits.map((l) => (
              <li key={l} className="py-4 text-[13px] leading-relaxed">{l}</li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="mx-auto max-w-6xl px-6 pb-10 text-xs text-faint">
        ResolveIQ is a demonstration project. The CollectionOps application and its data are fictional.
      </footer>
    </div>
  );
}
