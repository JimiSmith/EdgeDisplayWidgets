import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/client";
import type { TouchStatus } from "../types";

/** What the kiosk can say, each with a text of its own. */
const TROUBLE = new Set(["sideways", "permission", "error"]);

/**
 * Touch on niri: taps reach the dashboard and leave the desktop alone.
 *
 * Saves at once, like autostart: it may ask for the password, and what counts
 * is what the kiosk then says, not a draft in here.
 */
export function TouchCard({
  status,
  onStatus,
}: {
  status: TouchStatus & { offered: true };
  onStatus: (status: TouchStatus) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** What to run by hand after the password was not given. */
  const [command, setCommand] = useState<string | null>(null);

  const act = async (action: () => Promise<TouchStatus>) => {
    setBusy(true);
    setError(null);
    setCommand(null);
    try {
      const next = await action();
      onStatus(next);
      if (next.offered) setCommand(next.command ?? null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc));
    } finally {
      setBusy(false);
    }
  };

  const { enabled, state, layout } = status;
  return (
    <div className="card">
      <header>
        <h3>{t("touch.title")}</h3>
      </header>
      <p className="hint">{t("touch.help")}</p>

      <div className="row">
        <label htmlFor="direct-touch">{t("touch.direct")}</label>
        <div className="control">
          <input
            id="direct-touch"
            type="checkbox"
            checked={enabled}
            disabled={busy}
            onChange={(e) => {
              const on = e.target.checked;
              void act(() => api.setTouch(on));
            }}
          />
          {busy ? (
            <div className="hint">{t("touch.busy")}</div>
          ) : (
            enabled && (
              <div
                className={
                  state === "reading"
                    ? "device-text ok"
                    : state && TROUBLE.has(state)
                      ? "hint warn"
                      : "hint"
                }
              >
                {t(`touch.state_${state ?? "no_kiosk"}`)}
              </div>
            )
          )}
          <div className="hint">{t("touch.direct_help")}</div>
          {!enabled && !status.permitted && <div className="hint">{t("touch.password")}</div>}
          {command && (
            <>
              <div className="hint warn">{t("touch.denied")}</div>
              <Copyable text={command} />
            </>
          )}
          {error && <div className="hint warn">{error}</div>}
          <div className="inline wrap device-actions">
            {enabled && state === "permission" && (
              <button
                type="button"
                className="btn primary"
                disabled={busy}
                onClick={() => void act(() => api.setTouch(true))}
              >
                {t("touch.permit")}
              </button>
            )}
            {!enabled && status.permitted && (
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void act(api.removeTouchPermission)}
              >
                {t("touch.revoke")}
              </button>
            )}
          </div>
        </div>
      </div>

      {layout && (
        <div className="row">
          <label>{t("touch.pointer")}</label>
          <div className="control">
            <div className={layout.apart ? "device-text ok" : "hint warn"}>
              {t(layout.apart ? "touch.apart" : "touch.not_apart", { edge: layout.edge })}
            </div>
            <details className="device-log" open={!layout.apart}>
              <summary>{t("touch.config")}</summary>
              <div className="hint">{t("touch.config_help")}</div>
              <Copyable text={layout.config} />
            </details>
          </div>
        </div>
      )}
    </div>
  );
}

/** Text to run or paste elsewhere, with a button that copies it. */
function Copyable({ text }: { text: string }) {
  const { t } = useTranslation();
  const ref = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);

  // Selects it as well, so the keyboard still copies it should the button
  // fail. The clipboard API is not there in every WebKitGTK window.
  const copy = () => {
    const selection = window.getSelection();
    if (!ref.current || !selection) return;
    selection.selectAllChildren(ref.current);
    setCopied(document.execCommand("copy"));
  };

  return (
    <div className="device-log">
      <pre ref={ref}>{text}</pre>
      <button type="button" className="btn" onClick={copy}>
        {t(copied ? "touch.copied" : "touch.copy")}
      </button>
    </div>
  );
}
