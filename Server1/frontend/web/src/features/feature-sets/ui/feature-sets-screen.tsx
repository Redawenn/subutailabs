"use client";

import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { TableCard } from "@/shared/ui/table-card";
import { useFeatureSetsEditorController } from "../hooks/use-feature-sets-editor-controller";
import { type FeatureCard, type FeatureNode, type NodeType } from "../model/types";
import { FeatureCardItem } from "./feature-card-item";

function CardBuilderSection(props: {
  cards: FeatureCard[];
  cardErrors: Record<string, string>;
  loading: boolean;
  onAddCard: () => void;
  onDeleteCard: (cardId: string) => void;
  onUpdateCard: (cardId: string, mutator: (card: FeatureCard) => FeatureCard) => void;
  onResetCreateTemplate: (cardId: string) => void;
  onEditCreateCard: (cardId: string) => void;
  onCompleteCreateCard: (cardId: string) => Promise<void>;
  onAddNode: (cardId: string, nodeType: NodeType) => void;
  onDeleteNode: (cardId: string, nodeId: string) => void;
  onUpdateNode: (cardId: string, nodeId: string, patch: Partial<FeatureNode>) => void;
  onChangeNodeType: (cardId: string, nodeId: string, nextType: NodeType) => void;
}) {
  return (
    <div className="card">
      <h4>Feature Cards</h4>
      {props.cards.map((card, index) => (
        <FeatureCardItem
          key={card.id}
          card={card}
          cardIndex={index}
          cardError={props.cardErrors[card.id]}
          loading={props.loading}
          canDelete={props.cards.length > 1}
          onUpdateCard={(mutator) => props.onUpdateCard(card.id, mutator)}
          onDeleteCard={() => props.onDeleteCard(card.id)}
          onResetCreateTemplate={() => props.onResetCreateTemplate(card.id)}
          onEditCreateCard={() => props.onEditCreateCard(card.id)}
          onCompleteCreateCard={() => props.onCompleteCreateCard(card.id)}
          onAddNode={(nodeType) => props.onAddNode(card.id, nodeType)}
          onDeleteNode={(nodeId) => props.onDeleteNode(card.id, nodeId)}
          onUpdateNode={(nodeId, patch) => props.onUpdateNode(card.id, nodeId, patch)}
          onChangeNodeType={(nodeId, nextType) => props.onChangeNodeType(card.id, nodeId, nextType)}
        />
      ))}
      <div className="row" style={{ marginTop: 12 }}>
        <button type="button" onClick={props.onAddCard}>New Card</button>
      </div>
    </div>
  );
}

export function FeatureSetsScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useFeatureSetsEditorController({
    authedFetch,
    isLoaded,
    isSignedIn
  });

  return (
    <section className="app-page">
      <PageHeader
        title="Features"
        description="Build, compile, and save feature sets with the existing card workflow."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.listError ? <div className="card muted">{controller.listError}</div> : null}

      <form onSubmit={controller.onSubmit} className="card" style={{ display: "grid", gap: 12 }}>
        <h3>{controller.editingId ? "Edit Feature Set" : "New Feature Set"}</h3>

        <label>
          Name
          <input
            value={controller.name}
            onChange={(event) => controller.setName(event.target.value)}
            placeholder="my_feature_set"
          />
        </label>

        <label>
          Description (optional)
          <input
            value={controller.description}
            onChange={(event) => controller.setDescription(event.target.value)}
          />
        </label>

        <div className="card muted">
          <strong>Derived Mode:</strong> {controller.derivedMode}
        </div>

        <CardBuilderSection
          cards={controller.cards}
          cardErrors={controller.cardErrors}
          loading={controller.loading}
          onAddCard={controller.onAddCard}
          onDeleteCard={controller.onDeleteCard}
          onUpdateCard={controller.updateCard}
          onResetCreateTemplate={controller.resetCreateTemplate}
          onEditCreateCard={controller.onEditCreateCard}
          onCompleteCreateCard={controller.onCompleteCreateCard}
          onAddNode={controller.addNode}
          onDeleteNode={controller.deleteNode}
          onUpdateNode={controller.updateNode}
          onChangeNodeType={controller.changeNodeType}
        />

        <div className="row">
          <button type="submit" disabled={controller.loading}>
            {controller.editingId ? "Update" : "Create"}
          </button>
          <button type="button" onClick={controller.onReset} disabled={controller.loading}>Reset</button>
        </div>
      </form>

      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}

      <TableCard>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Mode</th>
              <th>Features</th>
              <th>Required Groups</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {controller.featureSets.map((item) => (
              <tr key={item.id}>
                <td>{item.name}</td>
                <td>{item.feature_mode}</td>
                <td>{item.feature_columns.join(", ")}</td>
                <td>{item.required_source_groups.join(", ")}</td>
                <td><button type="button" onClick={() => controller.onEdit(item.id)}>Edit</button></td>
              </tr>
            ))}
            {controller.featureSets.length === 0 && !controller.listLoading ? (
              <tr>
                <td colSpan={5} className="muted">No feature sets.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </TableCard>
    </section>
  );
}
