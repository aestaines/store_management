(() => {
  const byId = id => document.getElementById(id);
  const search = byId("batchSearch"), choices = byId("batchChoices");
  const previous = byId("batchPrev"), next = byId("batchNext"), retry = byId("batchRetry");
  const selected = new Map(JSON.parse(byId("batchInitial").textContent).map(m => [m.id, m]));
  let page = 1, timer, controller;

  function element(tag, classes, text) {
    const node = document.createElement(tag);
    node.className = classes;
    if (text) node.textContent = text;
    return node;
  }

  function identity(row, member) {
    const initials = member.name.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join("").toUpperCase();
    const avatar = element("span", "ap-avatar", initials);
    avatar.setAttribute("aria-hidden", "true");
    if (member.photo) {
      const image = new Image();
      image.alt = "";
      image.loading = "lazy";
      image.onerror = () => { avatar.textContent = initials; };
      avatar.replaceChildren(image);
      image.src = member.photo;
    }
    const person = element("span", "ap-person");
    const detail = [member.employee_id, "@" + member.username].filter(Boolean).join(" · ");
    person.append(element("span", "d-block fw-semibold", member.name),
                  element("small", "d-block text-body-secondary", detail));
    row.append(avatar, person);
  }

  function update() {
    byId("batchCount").textContent = selected.size + " selected";
    byId("batchPicked").textContent = selected.size + " selected";
    byId("batchEmpty").hidden = selected.size > 0;
    byId("batchReview").disabled = !selected.size;
    const list = byId("batchSelected");
    list.replaceChildren();
    for (const [id, member] of selected) {
      const row = element("div", "ap-row");
      identity(row, member);
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "personnel";
      input.value = id;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ap-remove btn btn-light rounded-circle";
      remove.textContent = "×";
      remove.setAttribute("aria-label", "Remove " + member.name + " @" + member.username);
      remove.onclick = () => {
        const index = [...selected.keys()].indexOf(id);
        selected.delete(id);
        update();
        const remaining = list.querySelectorAll("button");
        (remaining[index] || remaining[index - 1] || search).focus();
      };
      row.append(input, remove);
      list.append(row);
    }
    for (const box of choices.querySelectorAll("input")) {
      box.checked = selected.has(box.value);
      box.disabled = !box.checked && selected.size >= 100;
    }
  }

  async function load(number) {
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    previous.disabled = next.disabled = retry.hidden = true;
    choices.replaceChildren();
    byId("batchTotal").textContent = "";
    byId("batchStatus").textContent = "Searching…";
    const params = new URLSearchParams({ options: "1", q: search.value, page: number });
    try {
      const response = await fetch("?" + params, { signal });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (signal.aborted) return;
      byId("batchTotal").textContent = data.total + (data.total === 1 ? " person" : " people");
      if (!data.results.length) {
        choices.append(element("div", "ap-empty", search.value.trim()
          ? "No matches. Try another name or employee ID." : "No eligible personnel."));
      }
      for (const member of data.results) {
        const row = document.createElement("label");
        row.className = "ap-row";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.className = "form-check-input";
        box.value = member.id;
        box.onchange = () => {
          if (box.checked) selected.set(member.id, member);
          else selected.delete(member.id);
          update();
        };
        row.append(box);
        identity(row, member);
        const role = element("span", "ap-role text-body-secondary", member.position || "No position");
        role.prepend(element("span", "visually-hidden", "Current position: "));
        row.append(role);
        choices.append(row);
      }
      choices.scrollTop = 0;
      page = data.page;
      previous.disabled = page <= 1;
      next.disabled = page >= data.pages;
      byId("batchStatus").textContent = data.results.length
        ? "Page " + page + " of " + data.pages : "No eligible personnel found.";
      update();
    } catch {
      if (signal.aborted) return;
      byId("batchStatus").textContent = "Could not load personnel.";
      retry.hidden = false;
      retry.onclick = () => load(number);
    }
  }

  previous.onclick = () => load(page - 1);
  next.onclick = () => load(page + 1);
  search.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
  search.oninput = () => {
    controller?.abort();
    clearTimeout(timer);
    previous.disabled = next.disabled = retry.hidden = true;
    choices.replaceChildren();
    byId("batchTotal").textContent = "";
    byId("batchStatus").textContent = "Searching…";
    timer = setTimeout(() => load(1), 250);
  };
  update();
  load(1);
})();
