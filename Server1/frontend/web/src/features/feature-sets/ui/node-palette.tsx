import { Plus } from "lucide-react";
import { type NodeType } from "../model/types";

const GROUPS: Array<{ title: string; items: Array<{ type: NodeType; label: string }> }> = [
  {
    title: "Sources",
    items: [
      { type: "source", label: "Source" },
      { type: "const", label: "Constant" }
    ]
  },
  {
    title: "Operations",
    items: [
      { type: "window_op", label: "Window" },
      { type: "transform_op", label: "Transform" },
      { type: "binary_op", label: "Binary" },
      { type: "compare_op", label: "Compare" },
      { type: "logic_op", label: "Logic" },
      { type: "if_else", label: "If / Else" }
    ]
  },
  {
    title: "Destination",
    items: [{ type: "output", label: "Output" }]
  }
];

export function NodePalette({ onAdd }: { onAdd: (type: NodeType) => void }) {
  return (
    <aside className="workflow-side-panel">
      <h4>Node Palette</h4>
      {GROUPS.map((group) => (
        <div key={group.title} className="palette-group">
          <span>{group.title}</span>
          {group.items.map((item) => (
            <button key={item.type} type="button" className="palette-button" onClick={() => onAdd(item.type)}>
              <Plus size={14} />
              {item.label}
            </button>
          ))}
        </div>
      ))}
    </aside>
  );
}
