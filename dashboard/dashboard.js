// Extras for the settings page. It still saves without this file.
"use strict";

const form = document.querySelector("form[data-settings]");

if (form) {
  const field = (name) => form.elements.namedItem(name);
  const number = (name) => Number(field(name).value);
  const presets = form.querySelector("[data-presets]");
  const status = form.querySelector("[data-status]");
  const rows = [...form.querySelectorAll("tr[data-players]")];

  function refresh() {
    let turns = 3;
    rows.forEach((row, index) => {
      const low = Number(row.dataset.players);
      const counts = [0, 1, 2].map((column) => number(`role_${index}_${column}`));
      const left = low - counts[0] - counts[1] - counts[2];
      row.querySelector("[data-civilians]").textContent =
        left < 0 ? "Too many roles" : `${left} at ${low} players`;
      if (low === 10) turns = counts.filter((count) => count > 0).length;
    });
    const seconds = turns * number("night_seconds") + number("discussion_seconds") +
      5 * number("extra_player_seconds") + number("vote_seconds");
    form.querySelector("[data-estimate]").textContent = `up to ${Math.ceil(seconds / 60)} minutes`;
    for (const button of presets.children) {
      const values = Object.entries(JSON.parse(button.dataset.preset));
      button.setAttribute("aria-pressed",
        String(values.every(([name, value]) => field(name).value === String(value))));
    }
  }

  function changed() {
    status.textContent = "Unsaved changes";
    refresh();
  }

  for (const input of form.querySelectorAll("td input[type=number]")) {
    const box = document.createElement("div");
    box.className = "stepper";
    input.before(box);
    const step = (label, text, by) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = text;
      button.setAttribute("aria-label", `${label}: ${input.getAttribute("aria-label")}`);
      button.addEventListener("click", () => {
        const next = Number(input.value) + by;
        input.value = Math.min(Number(input.max), Math.max(Number(input.min), next));
        changed();
      });
      return button;
    };
    box.append(step("Fewer", "−", -1), input, step("More", "+", 1));
  }

  presets.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-preset]");
    if (!button) return;
    for (const [name, value] of Object.entries(JSON.parse(button.dataset.preset))) {
      field(name).value = value;
    }
    changed();
  });

  form.addEventListener("input", changed);
  presets.hidden = false;
}
