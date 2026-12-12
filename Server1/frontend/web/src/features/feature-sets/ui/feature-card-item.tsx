import { buildNodeLabel } from "../lib/card-factory";
import { type BuiltinFeature, type FeatureCard, type FeatureMode, type FeatureNode, type NodeType } from "../model/types";
import { NodeEditor } from "./node-editor";

type FeatureCardItemProps = {
  card: FeatureCard;
  cardIndex: number;
  cardError?: string;
  loading: boolean;
  canDelete: boolean;
  onUpdateCard: (mutator: (card: FeatureCard) => FeatureCard) => void;
  onDeleteCard: () => void;
  onResetCreateTemplate: () => void;
  onEditCreateCard: () => void;
  onCompleteCreateCard: () => Promise<void>;
  onAddNode: (nodeType: NodeType) => void;
  onDeleteNode: (nodeId: string) => void;
  onUpdateNode: (nodeId: string, patch: Partial<FeatureNode>) => void;
  onChangeNodeType: (nodeId: string, nextType: NodeType) => void;
};

function SelectModeCard({ card, onUpdateCard }: { card: FeatureCard; onUpdateCard: (mutator: (card: FeatureCard) => FeatureCard) => void }) {
  return (
    <div style={{ minWidth: 220 }}>
      <label>Built-in Feature</label>
      <select
        value={card.builtinKey}
        onChange={(event) =>
          onUpdateCard((prev) => ({
            ...prev,
            builtinKey: event.target.value as BuiltinFeature
          }))
        }
      >
        <option value="rsi">rsi</option>
        <option value="ema">ema</option>
        <option value="atr">atr</option>
      </select>
    </div>
  );
}

function CreateSummaryCard({ card, fixedOutputTargetLabel, onEdit }: { card: FeatureCard; fixedOutputTargetLabel: string; onEdit: () => void }) {
  return (
    <div style={{ marginTop: 8 }}>
      <p>
        <strong>Status:</strong> Completed
      </p>
      <p>
        <strong>Feature:</strong> {card.featureName}
      </p>
      <p>
        <strong>Node Count:</strong> {card.nodes.length} + 1 fixed output
      </p>
      <p>
        <strong>Output Input:</strong> {fixedOutputTargetLabel}
      </p>
      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" onClick={onEdit}>
          Edit
        </button>
      </div>
    </div>
  );
}

function NodeToolbar(props: { loading: boolean; onAddNode: (nodeType: NodeType) => void; onComplete: () => Promise<void> }) {
  return (
    <div className="row" style={{ marginTop: 8 }}>
      <button type="button" onClick={() => props.onAddNode("source")}>+ Source</button>
      <button type="button" onClick={() => props.onAddNode("const")}>+ Const</button>
      <button type="button" onClick={() => props.onAddNode("window_op")}>+ Window</button>
      <button type="button" onClick={() => props.onAddNode("transform_op")}>+ Transform</button>
      <button type="button" onClick={() => props.onAddNode("binary_op")}>+ Binary</button>
      <button type="button" onClick={() => props.onAddNode("compare_op")}>+ Compare</button>
      <button type="button" onClick={() => props.onAddNode("logic_op")}>+ Logic</button>
      <button type="button" onClick={() => props.onAddNode("if_else")}>+ IfElse</button>
      <button type="button" onClick={props.onComplete} disabled={props.loading}>Done</button>
    </div>
  );
}

export function FeatureCardItem(props: FeatureCardItemProps) {
  const nodeOptions = props.card.nodes
    .map((node, nodeIndex) => ({
      id: String(node.id || "").trim(),
      label: buildNodeLabel(node, nodeIndex)
    }))
    .filter((option) => option.id);

  const lastNodeIndex = props.card.nodes.length - 1;
  const fixedOutputTargetLabel =
    lastNodeIndex >= 0 ? buildNodeLabel(props.card.nodes[lastNodeIndex], lastNodeIndex) : "";

  return (
    <div className="card" style={{ marginTop: 12 }}>
      <p>
        <strong>Card {props.cardIndex + 1}</strong>
      </p>

      <div style={{ minWidth: 220 }}>
        <label>Card Mode</label>
        <select
          value={props.card.mode}
          onChange={(event) => props.onUpdateCard((prev) => ({ ...prev, mode: event.target.value as FeatureMode }))}
        >
          <option value="select">Select</option>
          <option value="create">Create</option>
        </select>
      </div>

      {props.card.mode === "select" ? <SelectModeCard card={props.card} onUpdateCard={props.onUpdateCard} /> : null}

      {props.card.mode === "create" && props.card.createCollapsed ? (
        <CreateSummaryCard card={props.card} fixedOutputTargetLabel={fixedOutputTargetLabel} onEdit={props.onEditCreateCard} />
      ) : null}

      {props.card.mode === "create" && !props.card.createCollapsed ? (
        <div style={{ marginTop: 8 }}>
          <div style={{ minWidth: 260 }}>
            <label>Feature Name</label>
            <input
              value={props.card.featureName}
              onChange={(event) => props.onUpdateCard((prev) => ({ ...prev, featureName: event.target.value }))}
            />
          </div>

          <div className="row" style={{ marginTop: 8 }}>
            <button type="button" onClick={props.onResetCreateTemplate}>Back to the Example Flow</button>
          </div>

          <div className="card" style={{ marginTop: 8 }}>
            <h4>Node Builder</h4>
            {props.card.nodes.map((node, nodeIndex) => (
              <NodeEditor
                key={`${props.card.id}_${node.id}_${nodeIndex}`}
                node={node}
                nodeIndex={nodeIndex}
                nodeInputOptions={nodeOptions.filter((option) => option.id !== node.id)}
                onChangeNodeType={(nextType) => props.onChangeNodeType(node.id, nextType)}
                onUpdateNode={(patch) => props.onUpdateNode(node.id, patch)}
                onDeleteNode={() => props.onDeleteNode(node.id)}
              />
            ))}

            <div className="card" style={{ marginTop: 8 }}>
              <p>
                <strong>Output (Fixed)</strong>
              </p>
              <div style={{ minWidth: 240 }}>
                <label>Input Node (automatic)</label>
                <input value={fixedOutputTargetLabel} disabled />
              </div>
            </div>

            <NodeToolbar loading={props.loading} onAddNode={props.onAddNode} onComplete={props.onCompleteCreateCard} />
          </div>
        </div>
      ) : null}

      {props.cardError ? <p className="muted">{props.cardError}</p> : null}

      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" onClick={props.onDeleteCard} disabled={!props.canDelete}>
          Delete Card
        </button>
      </div>
    </div>
  );
}
