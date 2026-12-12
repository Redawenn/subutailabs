"use client";

import { MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

type LinkAction = {
  label: string;
  href: string;
  disabled?: boolean;
};

type ButtonAction = {
  label: string;
  onSelect: () => void;
  disabled?: boolean;
  danger?: boolean;
};

type RowAction = LinkAction | ButtonAction;

function isLinkAction(action: RowAction): action is LinkAction {
  return "href" in action;
}

export function RowActionsMenu({ actions }: { actions: RowAction[] }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, []);

  return (
    <div className="row-actions" ref={rootRef}>
      <button
        type="button"
        className="row-actions__trigger"
        aria-label="Row actions"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <MoreHorizontal size={16} />
      </button>
      {open ? (
        <div className="row-actions__menu" role="menu">
          {actions.map((action) => {
            if (isLinkAction(action)) {
              if (action.disabled) {
                return <span key={action.label} className="row-actions__item is-disabled">{action.label}</span>;
              }
              return (
                <Link
                  key={action.label}
                  href={action.href}
                  className="row-actions__item"
                  role="menuitem"
                  onClick={() => setOpen(false)}
                >
                  {action.label}
                </Link>
              );
            }
            return (
              <button
                key={action.label}
                type="button"
                className={`row-actions__item${action.danger ? " is-danger" : ""}`}
                role="menuitem"
                disabled={action.disabled}
                onClick={() => {
                  action.onSelect();
                  setOpen(false);
                }}
              >
                {action.label}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
