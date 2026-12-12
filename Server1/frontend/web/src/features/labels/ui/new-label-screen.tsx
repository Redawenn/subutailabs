"use client";

import { useSearchParams } from "next/navigation";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { useLabelWizardController } from "../hooks/use-label-wizard-controller";
import { LabelWizard } from "./label-wizard";

export function NewLabelScreen() {
  const searchParams = useSearchParams();
  const duplicateFromId = searchParams.get("from");
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useLabelWizardController({
    mode: "create",
    duplicateFromId,
    authedFetch,
    isLoaded,
    isSignedIn
  });

  return (
    <LabelWizard
      title={duplicateFromId ? "Duplicate Label Set" : "Create Label Set"}
      description="Use the advanced 8-step flow to define objective settings, output format, and compatibility intent."
      controller={controller}
    />
  );
}
