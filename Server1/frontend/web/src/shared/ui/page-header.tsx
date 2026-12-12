import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

type PageHeaderBackLink = {
  href: string;
  label: string;
};

type PageHeaderProps = {
  eyebrow?: string;
  title: ReactNode;
  description?: string;
  actions?: ReactNode;
  backLink?: PageHeaderBackLink;
};

export function PageHeader({ eyebrow, title, description, actions, backLink }: PageHeaderProps) {
  return (
    <div className="page-header">
      <div>
        {backLink ? (
          <Link className="page-back-link" href={backLink.href}>
            <ArrowLeft size={15} />
            {backLink.label}
          </Link>
        ) : null}
        {eyebrow ? <p className="eyebrow">{eyebrow}</p> : null}
        <h1>{title}</h1>
        {description ? <p>{description}</p> : null}
      </div>
      {actions ? <div className="page-header__actions">{actions}</div> : null}
    </div>
  );
}
