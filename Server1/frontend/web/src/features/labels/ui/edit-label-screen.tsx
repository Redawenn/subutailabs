"use client";

import { useParams } from "next/navigation";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { useLabelWizardController } from "../hooks/use-label-wizard-controller";
import { LabelWizard } from "./label-wizard";

export function EditLabelScreen() {
  const params = useParams<{ labelSetId: string }>();
  const labelSetId = Array.isArray(params?.labelSetId) ? params.labelSetId[0] : params?.labelSetId || "";
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useLabelWizardController({
    mode: "edit",
    labelSetId,
    authedFetch,
    isLoaded,
    isSignedIn
  });

  return (
    <LabelWizard
      title="Edit Label Set"
      description="Update objective setup and save a refreshed canonical label specification."
      controller={controller}
    />
  );
}
