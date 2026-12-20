(() => {
  const editor = document.querySelector(".permission-editor");
  if (!editor) return;
  const form = editor.closest("form");
  const search = editor.querySelector("input[type=search]");
  const modules = [...editor.querySelectorAll("details")];
  const switches = root => [...root.querySelectorAll('[role="switch"]')];
  const all = switches(editor);
  const count = items => items.filter(item => item.checked).length;
  const original = document.getElementById("original-permissions");
  const saved = new Set(original ? JSON.parse(original.textContent).map(String) : []);
  const dialog = editor.querySelector("dialog");
  const expanded = new Map();

  function refresh() {
    const query = search.value.trim().toLowerCase();
    for (const group of modules) {
      const items = switches(group);
      const title = group.querySelector("strong").textContent.toLowerCase();
      for (const item of items) {
        const row = item.closest("label");
        row.hidden = !title.includes(query) && !row.textContent.toLowerCase().includes(query);
      }
      group.hidden = items.every(item => item.closest("label").hidden);
      if (query) {
        if (!expanded.has(group)) expanded.set(group, group.open);
        group.open = true;
      } else if (expanded.has(group)) {
        group.open = expanded.get(group);
        expanded.delete(group);
      }
      const bulk = group.querySelector("[data-bulk]");
      if (bulk) bulk.hidden = items.some(item => item.closest("label").hidden);
      group.querySelector(".badge").textContent = count(items) + " / " + items.length;
    }
    editor.querySelector("[data-empty]").hidden = modules.some(group => !group.hidden);
    editor.querySelector("output").textContent = count(all) + " of " + all.length + " selected";
  }

  editor.querySelector("[data-tools]").hidden = false;
  search.addEventListener("input", refresh);
  editor.addEventListener("change", refresh);
  editor.querySelector("[data-reset]").onclick = () => {
    for (const item of all) {
      if (!item.disabled) item.checked = original ? saved.has(item.value) : item.defaultChecked;
    }
    search.value = "";
    refresh();
  };
  for (const button of editor.querySelectorAll("[data-set]")) {
    button.onclick = () => {
      for (const item of switches(button.closest("details"))) {
        if (!item.disabled && !item.closest("label").hidden) item.checked = button.dataset.set === "on";
      }
      refresh();
    };
  }
  refresh();

  if (!dialog.showModal) return;
  const submit = form.querySelector('button:not([type]), button[type="submit"]');
  submit.textContent = original ? "Review changes" : "Review recommendation";
  dialog.querySelector("[data-back]").onclick = () => dialog.close();
  let confirmed = false;
  dialog.querySelector("[data-confirm]").onclick = () => {
    dialog.close();
    confirmed = true;
    form.requestSubmit(submit);
    confirmed = false;
  };
  form.addEventListener("submit", event => {
    if (confirmed) return;
    event.preventDefault();
    const list = dialog.querySelector("ul");
    list.replaceChildren();
    for (const item of all) {
      if (item.checked === saved.has(item.value)) continue;
      const row = document.createElement("li");
      row.textContent = (item.checked ? "Enable · " : "Disable · ") + item.closest("label").textContent.trim();
      list.append(row);
    }
    if (!list.children.length) {
      list.textContent = original ? "No changes to save." : "Select at least one action.";
    }
    dialog.querySelector("[data-confirm]").disabled = !list.children.length;
    dialog.showModal();
  });
})();
