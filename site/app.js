"use strict";

// Illustrations only. This public site never connects to the local app or captures a screen.
const demoNames = { identify: "Character file", ask: "Ask about this scene", react: "Watch buddy" };
const descriptions = {
  identify: "Identify a face. Recall their part in the story.",
  ask: "Ask a question, with context from what you’ve watched.",
  react: "Get a short reaction from your chosen watch buddy."
};
const demoButtons = document.querySelectorAll("[data-demo]");
const demoAnnouncement = document.getElementById("demo-announcement");

demoButtons.forEach(button => {
  button.addEventListener("click", () => {
    const selected = button.dataset.demo;
    if (!Object.hasOwn(demoNames, selected)) return;
    demoButtons.forEach(item => {
      const active = item.dataset.demo === selected;
      item.setAttribute("aria-pressed", String(active));
      document.getElementById(`${item.dataset.demo}-demo`).hidden = !active;
    });
    document.getElementById("card-label").textContent = demoNames[selected];
    document.getElementById("demo-description").textContent = descriptions[selected];
    demoAnnouncement.textContent = `${demoNames[selected]} preview selected. Illustrative FROM preview.`;
  });
});

const copyButton = document.getElementById("copy-command");
const copyStatus = document.getElementById("copy-status");

// Installation links reveal the command instead of landing on a closed disclosure.
document.querySelectorAll("[data-install-link]").forEach(link => {
  link.addEventListener("click", () => {
    const instructions = document.getElementById("installation");
    instructions.open = true;
    requestAnimationFrame(() => {
      copyButton.focus({ preventScroll: true });
      instructions.scrollIntoView({ block: "start" });
    });
  });
});

// Move the existing interactive card into the dialog: no duplicate IDs or handlers.
const preview = document.getElementById("preview");
const previewDialog = document.getElementById("preview-dialog");
const previewPlaceholder = document.createElement("div");
previewPlaceholder.className = "preview-placeholder";
document.getElementById("open-preview").addEventListener("click", () => {
  if (previewDialog.open) return;
  previewPlaceholder.style.height = `${preview.getBoundingClientRect().height}px`;
  preview.before(previewPlaceholder);
  document.getElementById("preview-dialog-stage").appendChild(preview);
  previewDialog.showModal();
  previewDialog.scrollTop = 0;
  document.body.classList.add("preview-open");
});
previewDialog.querySelector("[data-preview-close]").addEventListener("click", () => previewDialog.close());
previewDialog.addEventListener("click", event => {
  if (event.target === previewDialog) previewDialog.close();
});
previewDialog.addEventListener("close", () => {
  previewPlaceholder.replaceWith(preview);
  document.body.classList.remove("preview-open");
});

let resetCopy;
copyButton.addEventListener("click", async () => {
  const command = document.getElementById("install-command");
  const text = command.textContent.trim();
  clearTimeout(resetCopy);
  copyButton.disabled = true;
  try {
    if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
    await navigator.clipboard.writeText(text);
    copyStatus.textContent = "Copied. Paste into Terminal to get started.";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(command);
    const selection = window.getSelection();
    if (selection) { selection.removeAllRanges(); selection.addRange(range); }
    copyStatus.textContent = "Command selected. Press ⌘C (or Ctrl+C) to copy.";
  } finally { copyButton.disabled = false; }
  resetCopy = setTimeout(() => { copyStatus.textContent = ""; }, 6000);
});
