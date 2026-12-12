import { ArrowLeft, ArrowRight, BookOpen, CheckCircle2, Search } from "lucide-react";
import Link from "next/link";

const nav = ["Getting Started", "Runs Overview", "Datasets", "Models", "Artifacts", "API Boundaries"];
const steps = [
  ["Introduction", "Subutai helps you create datasets, save feature sets and models, launch runs, and review artifacts."],
  ["Create your first run", "Use New Run after a ready dataset, existing feature set, and ready LightGBM model exist."],
  ["Build features", "The current /features behavior stays unchanged in this phase and remains backend compile-backed."],
  ["Validate and compile", "Backend compile preview remains source of truth for feature plan validity."],
  ["Review backtest results", "Run detail reads compact result JSON and artifact references through backend APIs."],
  ["FAQ", "Billing, Reports, Settings, and new feature setup flows are intentionally out of scope for this phase."]
];

export default function DocsPage() {
  return (
    <div className="docs-shell">
      <div className="docs-shell__grid">
        <aside className="docs-sidebar">
          <strong>Documentation</strong>
          {nav.map((item, index) => <a key={item} className={index === 0 ? "is-active" : ""} href="#getting-started">{item}</a>)}
        </aside>
        <article className="docs-article" id="getting-started">
          <div className="card">
            <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input placeholder="Search docs..." /></label>
          </div>
          <section className="docs-hero" style={{ textAlign: "left", margin: 0 }}>
            <p className="eyebrow"><BookOpen size={14} /> Getting Started</p>
            <h1 className="public-title">Getting Started</h1>
            <p className="marketing-copy">Create your first run, build features using the existing workflow, and inspect backend-backed results.</p>
            <div className="row"><span className="soft-pill">10 min read</span><span className="soft-pill">Beginner</span><span className="soft-pill">Updated May 4, 2026</span></div>
          </section>
          {steps.map(([title, text], index) => (
            <section key={title} className="doc-step" id={title.toLowerCase().replaceAll(" ", "-")}>
              <p className="eyebrow">{index + 1}</p>
              <h2>{title}</h2>
              <p className="muted">{text}</p>
              {index === 0 ? (
                <div className="benefit-grid">
                  {["Visual workflows", "Reusable features", "Accurate backtests"].map((item) => <div key={item} className="benefit-card"><CheckCircle2 size={20} /><strong>{item}</strong></div>)}
                </div>
              ) : null}
            </section>
          ))}
          <div className="row row--between">
            <Link className="button secondary" href="/"><ArrowLeft size={16} /> Introduction</Link>
            <Link className="button secondary" href="/runs">Runs Overview <ArrowRight size={16} /></Link>
          </div>
        </article>
        <aside className="docs-toc">
          <strong>On this page</strong>
          {steps.map(([title], index) => <a key={title} className={index === 0 ? "is-active" : ""} href={`#${title.toLowerCase().replaceAll(" ", "-")}`}>{title}</a>)}
          <div className="card"><h3>Need help?</h3><p className="muted">Contact support for product or API questions.</p><a href="mailto:contact@subutailabs.com">Contact support</a></div>
        </aside>
      </div>
    </div>
  );
}
