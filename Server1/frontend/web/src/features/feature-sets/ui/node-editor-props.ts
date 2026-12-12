import { type FeatureNode } from "../model/types";

export type NodeOption = {
  id: string;
  label: string;
};

export type NodeEditorCallbacks = {
  onUpdateNode: (nodeId: string, patch: Partial<FeatureNode>) => void;
};
