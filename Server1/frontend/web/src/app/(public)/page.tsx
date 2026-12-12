import { ArrowRight, BarChart3, Box, CheckCircle2, Database, FileDown, GitBranch, Play, Shield, Workflow } from "lucide-react";
import Link from "next/link";

const capabilities = [
  { title: "Visual feature workflow builder", icon: Workflow, text: "Compose feature cards, validate plans, and keep every run versioned." },
  { title: "Dataset management", icon: Database, text: "Save reusable market windows with managed OHLCV, aggtrade, metrics, and mark price inputs." },
  { title: "Run orchestration", icon: Play, text: "Launch pointer-dispatched runs with backend-owned validation and live status projection." },
  { title: "Model training and backtesting", icon: BarChart3, text: "Train real LightGBM configurations and review artifact-backed backtest summaries." },
  { title: "Results analytics", icon: GitBranch, text: "Read compact result JSON, equity curves, terminal logs, and artifact previews." },
  { title: "Artifact export", icon: FileDown, text: "Download or preview persisted run outputs through backend ownership checks." }
];

const benefits = [
  ["Faster iteration", "From dataset to validated run without changing engine code."],
  ["Greater confidence", "Backend compile and immutable snapshots keep execution auditable."],
  ["Full reproducibility", "Runs preserve configs, events, results, and artifact references."],
  ["Production ready", "Control plane and compute plane stay separated by design."]
];

export default function LandingPage() {
  return (
    <div>
      <section className="marketing-hero-v2">
        <div>
          <p className="eyebrow">Run-based research</p>
          <h1>Build, test, and ship signals that <span>outperform.</span></h1>
          <p className="marketing-copy">
            Subutai is the control plane for quantitative research teams to build features,
            save LightGBM model configs, launch real training/backtest runs, and review artifacts with confidence.
          </p>
          <div className="row">
            <Link href="/sign-in" className="button primary">Get started free <ArrowRight size={16} /></Link>
            <a href="mailto:contact@subutailabs.com" className="button secondary">Book a demo</a>
          </div>
          <div className="hero-proof-grid">
            <span className="proof-pill"><CheckCircle2 size={16} /> No fake charts</span>
            <span className="proof-pill"><Shield size={16} /> Backend truth</span>
            <span className="proof-pill"><Box size={16} /> LightGBM only</span>
          </div>
        </div>
        <div className="product-preview" aria-label="Subutai product preview">
          <div className="product-preview__bar"><span className="brand-icon">SL</span><strong>RunMetrics</strong><span className="muted">Production</span></div>
          <div className="product-preview__body">
            <div className="preview-sidebar"><span /><span /><span /><span /><span /></div>
            <div className="preview-canvas">
              <div className="workflow-row"><span /><span /><span /><span /></div>
              <div className="workflow-row"><span /><span /><span /><span /></div>
              <div className="workflow-row"><span /><span /><span /><span /></div>
            </div>
            <div className="preview-inspector"><span /><span /><span /><span /></div>
          </div>
        </div>
      </section>

      <section className="marketing-section">
        <div className="capability-grid">
          {capabilities.map((item, index) => {
            const Icon = item.icon;
            return (
              <article key={item.title} className="capability-card">
                <Icon size={28} />
                <h3>{index + 1}. {item.title}</h3>
                <p className="muted">{item.text}</p>
              </article>
            );
          })}
        </div>
      </section>

      <section className="marketing-section">
        <h2>Built for quantitative teams who demand more</h2>
        <div className="benefit-grid">
          {benefits.map(([title, text]) => (
            <article key={title} className="benefit-card">
              <h3>{title}</h3>
              <p className="muted">{text}</p>
            </article>
          ))}
        </div>
        <div className="cta-band">
          <div>
            <h2>Ready to build better alpha?</h2>
            <p className="muted">Start with saved datasets, real feature sets, and artifact-backed run metrics.</p>
          </div>
          <div className="row">
            <Link href="/sign-in" className="button secondary">Get started free</Link>
            <a href="mailto:contact@subutailabs.com" className="button secondary">Book a demo</a>
          </div>
        </div>
      </section>
    </div>
  );
}
