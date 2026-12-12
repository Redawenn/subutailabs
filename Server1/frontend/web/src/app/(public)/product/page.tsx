import { BarChart3, CheckCircle2, Database, FileDown, GitBranch, Play, ShieldCheck, Workflow } from "lucide-react";
import Link from "next/link";

const productSections = [
  {
    title: "Reusable datasets",
    text: "Create saved 5m market windows with the source groups the engine actually supports.",
    icon: Database
  },
  {
    title: "Feature sets",
    text: "Keep the current compile-backed feature card workflow as the source of truth.",
    icon: Workflow
  },
  {
    title: "LightGBM models",
    text: "Save normalized LightGBM profiles without exposing unsupported model families.",
    icon: GitBranch
  },
  {
    title: "Run orchestration",
    text: "Launch immutable run packages and track backend-owned lifecycle status.",
    icon: Play
  }
];

const resultRows = [
  ["Run state", "created -> queued -> running -> uploading -> terminal"],
  ["Results", "metrics, summaries, equity curve"],
  ["Artifacts", "previewed through backend endpoints"],
  ["Debug", "kept behind explicit advanced panels"]
];

export default function ProductPage() {
  return (
    <div className="product-page">
      <section className="public-hero-compact">
        <div>
          <p className="eyebrow">Product</p>
          <h1 className="public-title">A control plane for real research runs.</h1>
          <p className="marketing-copy">
            Subutai connects saved datasets, feature sets, and LightGBM model configs into auditable
            training and backtest runs. The frontend stays visual; the backend remains the source of truth.
          </p>
          <div className="row">
            <Link className="button primary" href="/sign-in">Open workspace</Link>
            <Link className="button secondary" href="/docs">Read docs</Link>
          </div>
        </div>
        <div className="mini-window product-map">
          <div className="mini-window__bar"><span /><span /><span /><strong>Run package</strong></div>
          <div className="product-map__flow">
            {["Dataset", "Feature Set", "LightGBM", "Run", "Artifacts"].map((item, index) => (
              <div key={item} className="product-map__node">
                <span>{index + 1}</span>
                <strong>{item}</strong>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="marketing-section">
        <div className="capability-grid four">
          {productSections.map((item) => {
            const Icon = item.icon;
            return (
              <article key={item.title} className="capability-card">
                <Icon size={28} />
                <h3>{item.title}</h3>
                <p className="muted">{item.text}</p>
              </article>
            );
          })}
        </div>
      </section>

      <section className="product-detail-grid marketing-section">
        <article>
          <p className="eyebrow">Boundaries</p>
          <h2>Built around the existing system contract.</h2>
          <p className="muted">
            The app calls backend APIs only. It does not talk to NATS, Postgres, Docker, worker,
            or filesystem artifacts directly.
          </p>
          <div className="proof-list">
            <span><CheckCircle2 size={17} /> Backend validation remains authoritative</span>
            <span><ShieldCheck size={17} /> User-safe detail and debug data stay separated</span>
            <span><BarChart3 size={17} /> Charts use compact result JSON only</span>
            <span><FileDown size={17} /> Artifact previews go through ownership checks</span>
          </div>
        </article>
        <article className="card table-card">
          <div className="table-card__header"><h3>Runtime Surface</h3></div>
          <table>
            <tbody>
              {resultRows.map(([label, value]) => (
                <tr key={label}><td><strong>{label}</strong></td><td className="muted">{value}</td></tr>
              ))}
            </tbody>
          </table>
        </article>
      </section>
    </div>
  );
}
