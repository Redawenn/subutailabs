import Link from "next/link";
import type { ReactNode } from "react";

type ActionTileProps = {
  href: string;
  icon: ReactNode;
  label: string;
};

export function ActionTile({ href, icon, label }: ActionTileProps) {
  return (
    <Link className="action-card" href={href}>
      {icon}
      <span>{label}</span>
    </Link>
  );
}
