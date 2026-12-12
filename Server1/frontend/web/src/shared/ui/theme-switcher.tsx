"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "@/shared/ui/theme-provider";

export function ThemeSwitcher() {
  const { mode, resolvedTheme, setMode } = useTheme();
  const activeTheme = mode === "system" ? resolvedTheme : mode;

  return (
    <div className="theme-toggle" role="group" aria-label="Theme">
      <button
        type="button"
        className={`theme-toggle__button${activeTheme === "light" ? " is-active" : ""}`}
        onClick={() => setMode("light")}
        aria-label="Light theme"
        aria-pressed={activeTheme === "light"}
      >
        <Sun size={16} />
      </button>
      <button
        type="button"
        className={`theme-toggle__button${activeTheme === "dark" ? " is-active" : ""}`}
        onClick={() => setMode("dark")}
        aria-label="Dark theme"
        aria-pressed={activeTheme === "dark"}
      >
        <Moon size={16} />
      </button>
    </div>
  );
}
