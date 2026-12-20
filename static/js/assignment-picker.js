(() => {
  const get = key => document.getElementById("batch" + key);
  const selected = new Map(JSON.parse(get("Initial").textContent).map(m => [m.id, m.label]));
  const limit = 100;
  const all = get("All"), body = get("Choices"), search = get("Search");
  let controller, timer;
  const element = (tag, classes, text) => {
    const node = document.createElement(tag);
    node.className = classes;
    if (text) node.textContent = text;
    return node;
  };

  function update() {
    const count = selected.size;
    get("Count").textContent = count + " selected" + (count === limit ? " · Limit reached" : "");
    get("Review").disabled = get("Clear").hidden = !count;
    const list = get("Selected");
    list.replaceChildren();
    for (const [id, label] of selected) {
      const hidden = element("input", "");
      hidden.type = "hidden";
      hidden.name = "personnel";
      hidden.value = id;
      const remove = element("button", "btn btn-sm btn-outline-primary text-break", label + " ×");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove " + label);
      remove.onclick = () => { selected.delete(id); update(); };
      list.append(hidden, remove);
    }
    const boxes = [...body.querySelectorAll("input")];
    let checked = 0;
    for (const box of boxes) {
      box.checked = selected.has(box.value);
      if (box.checked) checked++;
      box.disabled = !box.checked && count >= limit;
      box.closest("tr").classList.toggle("is-selected", box.checked);
    }
    all.checked = !!checked && checked === boxes.length;
    all.indeterminate = checked > 0 && checked < boxes.length;
    all.disabled = !boxes.length || (!checked && count >= limit);
  }

  function person(member) {
    const row = element("tr", "");
    const choice = element("td", "org-check");
    const box = element("input", "form-check-input");
    box.type = "checkbox";
    box.value = member.id;
    box.setAttribute("aria-label", member.label);
    box.onchange = () => {
      if (box.checked && selected.size < limit) selected.set(member.id, member.label);
      else selected.delete(member.id);
      update();
    };
    choice.append(box);
    const identity = element("td", "");
    const group = element("div", "org-person");
    const avatar = element(member.photo ? "img" : "span", "org-avatar");
    if (member.photo) {
      avatar.src = member.photo;
      avatar.alt = "";
      avatar.loading = "lazy";
    } else {
      avatar.textContent = member.name.trim().split(/\s+/).slice(0, 2).map(s => s[0]).join("").toUpperCase();
    }
    const details = element("div", "");
    const title = member.position || "Unassigned";
    details.append(element("strong", "", member.name), element("div", "org-sub d-none d-md-block", "@" + member.username),
      element("div", "org-sub d-md-none", member.employee), element("div", "org-sub d-sm-none", [title, member.unit].filter(Boolean).join(" · ")));
    group.append(avatar, details);
    identity.append(group);
    const position = element("td", "d-none d-sm-table-cell", title);
    if (member.unit) position.append(element("div", "org-sub", member.unit));
    const status = element("td", "");
    status.append(element("span", "org-pill is-" + member.status, member.status === "active" ? "Active" : "Pending"));
    row.append(choice, identity, element("td", "d-none d-md-table-cell", member.employee), position, status);
    row.onclick = event => { if (event.target !== box) box.click(); };
    return row;
  }

  function paginate(data) {
    const nav = get("Pages");
    const button = (page, label, icon) => {
      const current = !icon && page === data.page;
      const item = element("span", current ? "page-item active" : "page-item");
      const link = element("button", "page-link", icon ? "" : page);
      link.type = "button";
      link.setAttribute("aria-label", label);
      if (icon) link.append(element("i", "fa-solid fa-angle-" + icon));
      if (current) link.setAttribute("aria-current", "page");
      link.disabled = current || page < 1 || page > data.pages;
      link.onclick = () => load(page);
      item.append(link);
      nav.append(item);
    };
    if (data.pages < 2) return;
    button(data.page - 1, "Previous page", "left");
    for (const number of data.range) {
      if (typeof number === "number") button(number, "Page " + number);
      else nav.append(element("span", "page-link", number));
    }
    button(data.page + 1, "Next page", "right");
  }

  async function load(page = 1) {
    clearTimeout(timer);
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    get("Retry").hidden = all.disabled = true;
    get("Pages").replaceChildren();
    get("Range").textContent = "";
    get("Status").textContent = "Searching…";
    body.replaceChildren();
    const params = new URLSearchParams({options: "1", page, q: search.value, status: get("Filter").value,
      assignment: get("Assignment").value, per_page: get("Size").value});
    try {
      const response = await fetch("?" + params, { signal });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (signal.aborted) return;
      body.append(...data.results.map(person));
      if (!data.count) {
        const empty = element("td", "text-center text-muted py-5", "No eligible personnel found.");
        empty.colSpan = 5;
        body.insertRow().append(empty);
      }
      get("Range").textContent = data.start + "–" + data.end + " of " + data.count + " records";
      get("Status").textContent = data.count ? "Page " + data.page + " of " + data.pages : "";
      paginate(data);
      update();
    } catch {
      if (signal.aborted) return;
      get("Status").textContent = "Could not load personnel.";
      get("Retry").hidden = false;
      get("Retry").onclick = () => load(page);
    }
  }

  all.onchange = () => {
    const check = all.checked;
    for (const box of body.querySelectorAll("input")) {
      if (!check) selected.delete(box.value);
      else if (selected.size < limit) selected.set(box.value, box.getAttribute("aria-label"));
    }
    update();
  };
  get("Clear").onclick = () => { selected.clear(); update(); };
  get("Reset").onclick = () => {
    search.value = get("Assignment").value = get("Filter").value = "";
    load();
  };
  for (const filter of ["Size", "Filter", "Assignment"]) get(filter).onchange = () => load();
  search.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); load(); } };
  search.oninput = () => {
    controller?.abort();
    clearTimeout(timer);
    timer = setTimeout(load, 250);
  };
  update();
  load();
})();
