"use client";

import { SignInButton, useAuth } from "@clerk/nextjs";
import { ArrowRight, ChevronDown } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { PublicFooter } from "@/shared/ui/public-footer";
import { ThemeSwitcher } from "@/shared/ui/theme-switcher";

export function PublicShell({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn } = useAuth();

  return (
    <div className="public-shell">
      <header className="public-shell__header">
        <Link href="/" className="public-brand">
          <span className="brand-icon">SL</span>
          <span>Subutai Labs</span>
        </Link>
        <nav className="public-shell__nav" aria-label="Public navigation">
          <Link href="/product">Product <ChevronDown size={13} /></Link>
          <Link href="/pricing">Pricing</Link>
          <Link href="/docs">Docs</Link>
          <Link href="/legal">Company <ChevronDown size={13} /></Link>
        </nav>
        <div className="public-shell__actions">
          <ThemeSwitcher />
          {!isLoaded ? null : isSignedIn ? (
            <Link href="/overview" className="button primary">Open App <ArrowRight size={16} /></Link>
          ) : (
            <>
              <SignInButton mode="redirect" forceRedirectUrl="/overview">
                <button type="button" className="button secondary">Sign in</button>
              </SignInButton>
              <SignInButton mode="redirect" forceRedirectUrl="/overview">
                <button type="button" className="button primary">Get started <ArrowRight size={16} /></button>
              </SignInButton>
            </>
          )}
        </div>
      </header>
      <main className="public-shell__main">
        {children}
        <PublicFooter />
      </main>
    </div>
  );
}
