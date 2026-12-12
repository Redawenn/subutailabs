import { ArrowRight, Check, HelpCircle } from "lucide-react";
import Link from "next/link";

const plans = [
  {
    name: "Free",
    price: "$0",
    credits: "Try core workflow",
    features: [
      "Basic and advanced run access",
      "Preset model profiles",
      "Strict monthly and parallel limits",
      "Core result visibility in app"
    ]
  },
  {
    name: "Starter",
    price: "$49",
    credits: "Individual paid plan",
    featured: true,
    features: [
      "Higher entity and run limits",
      "Custom LightGBM hyperparameters",
      "Summary artifact export",
      "Optimizer access with monthly allowance"
    ]
  },
  {
    name: "Pro",
    price: "$199",
    credits: "Advanced heavy usage",
    features: [
      "High parallel and monthly allowances",
      "Broader optimizer trial capacity",
      "Full artifact export access",
      "Longer artifact retention"
    ]
  }
];

const compareRows = [
  ["Plan tier", "Free", "Starter", "Pro"],
  ["Model controls", "Preset only", "Editable", "Editable"],
  ["Export tier", "None", "Summary", "Full"],
  ["Optimizer", "No", "Yes", "Yes"],
  ["Parallel runs", "1", "2", "6"],
  ["Retention", "7 days", "30 days", "120 days"],
  ["Audience", "Trial", "Individual", "Advanced"]
];

const faqs = [
  "What are credits and how are they used?",
  "Do unused credits roll over?",
  "Can I upgrade or downgrade anytime?",
  "Is there a free trial?",
  "What happens if I exceed my credits?",
  "Do you offer discounts for annual billing?"
];

export default function PricingPage() {
  return (
    <div className="prose-page">
      <section className="pricing-hero">
        <h1 className="public-title">Plans built for every stage of your quant journey</h1>
        <p className="marketing-copy">Entitlements are enforced server-side. Usage details are visible in-app after sign-in.</p>
        <div className="billing-toggle" aria-label="Billing period">
          <span className="is-active">Monthly</span>
          <span>Annual</span>
          <span>Save 20%</span>
        </div>
      </section>

      <section className="pricing-cards">
        {plans.map((plan) => (
          <article key={plan.name} className={`plan-card ${plan.featured ? "is-featured" : ""}`}>
            <div className="row row--between"><h2>{plan.name}</h2>{plan.featured ? <span className="soft-pill">Most popular</span> : null}</div>
            <p className="muted">Build, test, and scale with confidence.</p>
            <div className="plan-price"><strong>{plan.price}</strong><span className="muted">USD / month</span></div>
            <span className="proof-pill">{plan.credits}</span>
            <Link href="/sign-in" className="button primary" style={{ width: "100%", marginTop: 18 }}>Start free</Link>
            <ul>{plan.features.map((feature) => <li key={feature}><Check size={14} /> {feature}</li>)}</ul>
          </article>
        ))}
      </section>

      <section className="enterprise-row marketing-section">
        <article className="card row row--between">
          <div>
            <h2>Enterprise</h2>
            <p className="muted">Need more scale, custom integrations, or on-prem solutions?</p>
          </div>
          <button type="button" className="button secondary" disabled>Contact sales <ArrowRight size={16} /></button>
        </article>
      </section>

      <section className="faq-grid">
        <div className="compare-table">
          <table>
            <thead><tr><th>Compare plans</th><th>Free</th><th>Starter</th><th>Pro</th></tr></thead>
            <tbody>{compareRows.map((row) => <tr key={row[0]}>{row.map((cell) => <td key={cell}>{cell}</td>)}</tr>)}</tbody>
          </table>
        </div>
        <aside className="faq-card">
          <h3 style={{ padding: 16, margin: 0 }}>Frequently asked questions</h3>
          {faqs.map((faq) => <details key={faq}><summary>{faq}</summary><p className="muted">Contact support for the current commercial policy.</p></details>)}
          <div className="card" style={{ margin: 16 }}><HelpCircle size={24} /><h3>Still have questions?</h3><a href="mailto:contact@subutailabs.com">Contact support</a></div>
        </aside>
      </section>
    </div>
  );
}
