import type { ReactNode } from "react";
import { PublicShell } from "@/features/app-shell";

export default function PublicLayout({ children }: { children: ReactNode }) {
  return <PublicShell>{children}</PublicShell>;
}
