"use client";

import { useSearchParams } from "next/navigation";
import { BasicRunScreen } from "./basic-run-screen";
import { NewRunScreen } from "./new-run-screen";
import { RuleBasedRunScreen } from "./rule-based-run-screen";

type RunMode = "basic" | "advanced" | "rule-based";

function resolveMode(raw: string | null): RunMode {
  const normalized = String(raw || "").trim().toLowerCase();
  if (normalized === "basic") return "basic";
  if (normalized === "rule-based") return "rule-based";
  return "advanced";
}

export function NewRunModeShell() {
  const searchParams = useSearchParams();
  const mode = resolveMode(searchParams.get("mode"));
  const welcome = String(searchParams.get("welcome") || "") === "1";

  if (mode === "basic") {
    return <BasicRunScreen welcome={welcome} />;
  }
  if (mode === "rule-based") {
    return <RuleBasedRunScreen />;
  }
  return <NewRunScreen />;
}
