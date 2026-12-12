"use client";

import { ArrowRight, Calendar, FileText, Mail, Printer, Shield, ShieldCheck } from "lucide-react";

const cards = [
  ["Terms of Service", "The rules and terms for using Subutai."],
  ["Privacy Policy", "How run metadata and account data are handled."],
  ["Cookie Policy", "How similar browser technologies may be used."],
  ["Acceptable Use", "What can and cannot be done on the platform."],
  ["Contact Legal", "Questions about terms or legal requests."]
];

const toc = ["Acceptance of Terms", "Description of Service", "User Accounts", "Fees and Payment", "Acceptable Use", "Data and Privacy", "Disclaimers", "Contact"];

export default function LegalPage() {
  return (
    <div className="legal-layout">
      <section className="legal-hero" style={{ textAlign: "left", marginLeft: 0 }}>
        <h1 className="public-title">Terms & Legal</h1>
        <p className="marketing-copy">Legal terms, policies, and guidelines that govern your use of Subutai and protect your data and privacy.</p>
        <span className="soft-pill"><Calendar size={16} /> Effective date: May 4, 2026</span>
      </section>

      <section className="legal-card-grid">
        {cards.map(([title, text], index) => (
          <article key={title} className="legal-card">
            {index === 4 ? <Mail size={26} /> : <Shield size={26} />}
            <h3>{title}</h3>
            <p className="muted">{text}</p>
            <a href={index === 4 ? "mailto:contact@subutailabs.com" : "#terms"}>Read more <ArrowRight size={14} /></a>
          </article>
        ))}
      </section>

      <section className="legal-content-grid marketing-section">
        <aside className="legal-toc">
          <strong>On this page</strong>
          {toc.map((item, index) => <a key={item} className={index === 0 ? "is-active" : ""} href="#terms">{index + 1}. {item}</a>)}
          <div className="card"><ShieldCheck size={24} /><h3>Need help?</h3><p className="muted">Our legal team can help with terms questions.</p><a href="mailto:contact@subutailabs.com">Contact legal</a></div>
        </aside>
        <article className="legal-panel" id="terms">
          <section className="legal-section">
            <h2>Terms of Service</h2>
            <p className="muted">These Terms govern access to and use of Subutai websites, applications, and services.</p>
            <h3>1. Acceptance of Terms</h3>
            <p>By creating an account, accessing, or using the service, you agree to be bound by these Terms.</p>
            <h3>2. Description of Service</h3>
            <p>Subutai provides a run-based platform for quantitative research workflows including data setup, model configuration, backtesting, and analytics.</p>
            <h3>3. User Accounts</h3>
            <p>You are responsible for accurate account information and for activity under your account.</p>
            <h3>4. Fees and Payment</h3>
            <p>Pricing is informational in this phase. No billing or entitlement system is implemented by this redesign.</p>
            <div className="row" style={{ borderTop: "1px solid var(--line)", paddingTop: 18 }}>
              <a className="button secondary" href="/legal/subutai-terms.txt" download><FileText size={16} /> Download legal document</a>
              <button className="button secondary" type="button" onClick={() => window.print()}><Printer size={16} /> Print</button>
            </div>
          </section>
        </article>
      </section>
    </div>
  );
}

