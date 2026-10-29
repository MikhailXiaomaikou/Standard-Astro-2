import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import HelpPage from "../pages/Help/HelpPage";
import { useI18n } from "../i18n";
import { Icon } from "./shell/Icon";

export default function HelpDrawer() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const titleId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const trigger = triggerRef.current;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      trigger?.focus();
    };
  }, [open]);

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="shell-icon-btn help-drawer-trigger"
        onClick={() => setOpen(true)}
        aria-label={t("help.button_label")}
        aria-expanded={open}
        title={t("help.drawer_title")}
      >
        <Icon name="help" />
      </button>
      {/* Portal to <body>: the trigger lives in the top bar, whose
          backdrop-filter would otherwise become the containing block for
          this position:fixed drawer and clip it to the bar's height. */}
      {open && createPortal(
        <div className="help-drawer-backdrop" onClick={() => setOpen(false)}>
          <div
            className="help-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="help-drawer-header">
              <h2 id={titleId}>{t("help.drawer_title")}</h2>
              <button ref={closeRef} type="button" onClick={() => setOpen(false)} aria-label={t("common.close")} className="help-drawer-close">&times;</button>
            </div>
            <div className="help-drawer-body">
              <HelpPage />
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
