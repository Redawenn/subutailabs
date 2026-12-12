import { BriefcaseBusiness, Code2, Mail } from "lucide-react";
import Link from "next/link";

const footerGroups = [
  { title: "Product", links: [["Overview", "/product"], ["Pricing", "/pricing"], ["Docs", "/docs"]] },
  { title: "Resources", links: [["Guides", "/docs"], ["API Boundaries", "/docs"], ["Status", "mailto:contact@subutailabs.com"]] },
  { title: "Company", links: [["Contact", "mailto:contact@subutailabs.com"], ["Security", "mailto:security@subutailabs.com"], ["Legal", "/legal"]] },
  { title: "Legal", links: [["Terms", "/legal"], ["Privacy", "/legal"], ["Data Processing", "/legal"]] }
];

export function PublicFooter() {
  return (
    <footer className="public-footer">
      <div>
        <Link href="/" className="public-brand">
          <span className="brand-icon">SL</span>
          <span>Subutai Labs</span>
        </Link>
        <p>Build, test, and ship signals that outperform.</p>
        <div className="footer-socials">
          <a aria-label="GitHub" href="https://github.com"><Code2 size={17} /></a>
          <a aria-label="LinkedIn" href="https://www.linkedin.com"><BriefcaseBusiness size={17} /></a>
          <a aria-label="Email" href="mailto:contact@subutailabs.com"><Mail size={17} /></a>
        </div>
      </div>
      {footerGroups.map((group) => (
        <div key={group.title}>
          <strong>{group.title}</strong>
          {group.links.map(([label, href]) => (
            <Link key={label} href={href}>{label}</Link>
          ))}
        </div>
      ))}
    </footer>
  );
}
