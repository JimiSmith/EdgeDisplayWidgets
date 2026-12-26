/** `dismissed` is Escape: the question was closed without an answer. */
export type Answer = "accepted" | "rejected" | "dismissed";

/**
 * Asks a yes or no question over the page.
 *
 * Used instead of `window.confirm`, which the web view on a Mac answers with
 * "no" without showing anything.
 */
export function askConfirm(
  question: string,
  labels: { accept: string; reject: string },
  kind: "primary" | "danger" = "danger",
): Promise<Answer> {
  const dialog = document.createElement("dialog");
  dialog.className = "confirm-dialog";

  const text = document.createElement("p");
  text.textContent = question;

  const buttons = document.createElement("footer");
  buttons.className = "modal-foot";
  const addButton = (label: string, className: string, answer: Answer) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    button.addEventListener("click", () => dialog.close(answer));
    buttons.append(button);
    return button;
  };
  addButton(labels.reject, "btn", "rejected");
  const accept = addButton(labels.accept, `btn ${kind}`, "accepted");

  // The page below listens for Escape and shortcuts on the window.
  dialog.addEventListener("keydown", (event) => event.stopPropagation());
  dialog.append(text, buttons);
  document.body.append(dialog);

  return new Promise((resolve) => {
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve((dialog.returnValue || "dismissed") as Answer);
    });
    dialog.showModal();
    accept.focus();
  });
}
