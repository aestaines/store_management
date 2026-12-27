(() => {
  "use strict";
  const $ = id => document.getElementById("pm-" + id);
  const { rows, personal, sources } = JSON.parse($("data").textContent);
  const items = row => [row, ...row.actions];
  const live = row => row.actions.filter(a => a.available);
  const values = new Map(rows.flatMap(row => items(row).map(a => [a.key, a.value])));
  const get = a => values.get(a.key);
  const on = a => get(a) === "allow" || (get(a) === "inherit" && a.inherited);
  const changed = row => items(row).some(a => get(a) !== a.value);
  const base = row => live(row).find(a => a.base);
  const effective = row => !row.reason && on(row) && (!base(row) || on(base(row))) &&
    (!live(row).length || live(row).some(on));
  const group = row => row.app + " / " + row.module;
  const expanded = new Set();
  let section = "", saving = false;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  function button(label, cls, click) {
    const node = el("button", cls, label);
    node.type = "button";
    node.onclick = click;
    return node;
  }
  function clear(row) {
    for (const a of row.actions) {
      if (personal && get(a) === "deny") continue;
      values.set(a.key, personal ? "inherit" : "deny");
    }
  }
  function setPage(row, value) {
    const before = on(row);
    values.set(row.key, value);
    if (!on(row) || !before) clear(row);
    if (on(row) && base(row) && !on(base(row))) values.set(base(row).key, "allow");
    if (on(row) && !base(row) && live(row).length === 1) values.set(live(row)[0].key, "allow");
  }
  function update(row, a, value) {
    if (row === a) {
      setPage(row, value);
      if (on(row)) expanded.add(row.key);
    } else {
      values.set(a.key, value);
      if (on(a)) {
        if (!on(row)) setPage(row, "allow");
        values.set(a.key, value);
        if (base(row) && !on(base(row))) values.set(base(row).key, "allow");
      } else {
        if (a.base || !base(row) && live(row).length === 1) setPage(row, "deny");
        for (const dep of live(row).filter(d => d.requires === a.key && on(d))) values.set(dep.key, "deny");
      }
    }
    draw();
    document.getElementById("pm-field-" + a.key)?.focus({preventScroll:true});
  }
  function field(row, a) {
    const node = el(personal ? "select" : "input", personal ? "form-select form-select-sm" : "form-check-input");
    node.id = "pm-field-" + a.key;
    node.setAttribute("aria-label", row.label + (a === row ? " page" : " · " + a.label));
    if (personal) {
      node.add(new Option("Inherit (" + (a.inherited ? "on" : "off") + ")", "inherit"));
      node.add(new Option("Allow", "allow"));
      node.add(new Option("Deny", "deny"));
      node.value = get(a);
    } else {
      node.type = "checkbox";
      node.checked = on(a);
      if (row === a) node.setAttribute("role", "switch");
    }
    node.onchange = () => update(row, a, personal ? node.value : node.checked ? "allow" : "deny");
    return node;
  }
  function card(row) {
    const box = el("article", "pm-page"), line = el("div", "pm-line");
    box.dataset.on = effective(row);
    const open = expanded.has(row.key);
    const label = el("span", "", row.label);
    const count = live(row).filter(on).length;
    const info = row.reason || (effective(row) ? "Granted" : on(row) ? "Missing required action" : "Not granted");
    label.append(el("small", "", info + (live(row).length && !row.reason ?
      " · " + count + " of " + live(row).length + " actions" : "") + (changed(row) ? " · Changed" : "")));
    if (!row.reason && !base(row) && live(row).length === 1)
      label.append(el("small","","Includes permission to " + live(row)[0].label.toLowerCase()));
    const toggle = button("", "pm-toggle", () => {
      if (open) expanded.delete(row.key); else expanded.add(row.key);
      draw();
      document.getElementById("pm-open-" + row.key)?.focus({preventScroll:true});
    });
    toggle.id = "pm-open-" + row.key;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.append(el("i", "fa-solid fa-chevron-" + (open ? "down" : "right")), label);
    line.append(toggle);
    if (row.reason) line.append(el("i", "fa-solid fa-lock text-body-secondary"));
    else {
      const wrap = el("label", personal ? "" : "form-check form-switch");
      wrap.append(field(row, row));
      line.append(wrap);
    }
    box.append(line);
    if (!open) return box;
    if (row.exceptions.length) box.append(el("div","pm-warning","Individual exceptions · " + row.exceptions.join(" • ")));
    if (row.reason) {
      box.append(el("p","m-3 small", "This page cannot be assigned here. Existing settings are preserved."));
      return box;
    }
    const tools = el("div", "pm-options");
    const option = (text, fn) => tools.append(button(text, "btn btn-sm btn-outline-secondary", () => { fn(); draw(); }));
    if (personal) option("Inherit entire page", () => items(row).forEach(a => values.set(a.key,"inherit")));
    if (!personal && base(row)) {
      option("View only", () => { clear(row); setPage(row,"allow"); });
      option("Add standard actions", () => {
        setPage(row,"allow");
        live(row).filter(a => !a.sensitive && !a.requires).forEach(a => values.set(a.key,"allow"));
      });
    }
    option(personal ? "Deny page" : "Clear page", () => setPage(row,"deny"));
    box.append(tools);
    if (!row.actions.length) return box;
    const sections = [
      ["Standard actions", live(row).filter(a => !a.sensitive)],
      ["Sensitive actions", live(row).filter(a => a.sensitive)],
      ["Unavailable actions", row.actions.filter(a => !a.available)]
    ];
    for (const [title, actions] of sections) {
      if (!actions.length) continue;
      const panel = el(title === "Unavailable actions" ? "details" : "div", "pm-section");
      const heading = el(panel.tagName === "DETAILS" ? "summary" : "h4", "pm-category", title + " (" + actions.length + ")");
      panel.append(heading);
      if (panel.tagName === "DETAILS") panel.open = actions.some(a=>on(a)) ||
        Boolean($("search").value.trim() && actions.some(a=>a.label.toLowerCase().includes($("search").value.trim().toLowerCase())));
      const grid = el("div","pm-actions");
      actions.sort((a,b)=>Number(b.base)-Number(a.base) || Number(!!a.requires)-Number(!!b.requires));
      for (const a of actions) {
        const tile = el("label","pm-action"), name = el("span","",a.label);
        const dep = row.actions.find(d => a.requires === d.key);
        if (a.available) {
          const control = field(row,a);
          if (dep && !on(dep)) control.disabled = true;
          if (a.base) name.append(el("small","","Required for page access"));
          if (a.sensitive || !base(row)) name.append(el("small","", "Sensitive · review individually"));
          if (dep) name.append(el("small","", "Requires " + dep.label));
          if (personal) tile.append(name,control); else tile.append(control,name);
        } else {
          name.append(el("small","",on(a) ? "Unavailable · saved grant" : "Unavailable"));
          tile.append(el("i","fa-solid fa-lock text-body-secondary"),name);
        }
        grid.append(tile);
      }
      panel.append(grid);
      box.append(panel);
    }
    return box;
  }
  function draw() {
    const query = $("search").value.trim().toLowerCase(), filter = $("filter").value;
    const dirty = rows.filter(changed);
    const matches = rows.filter(r => (!query || [group(r),...items(r).map(a=>a.label)].join(" ").toLowerCase().includes(query)) &&
      ({all:true, on:effective(r), off:!r.reason && !effective(r), locked:!!r.reason, changed:changed(r)})[filter]);
    const index = $("index");
    index.replaceChildren();
    function entry(key,label,list) {
      const btn = button(label,"",()=>{section=key;draw();});
      btn.setAttribute("aria-pressed",String(key===section));
      btn.append(el("small","",list.filter(effective).length + "/" + list.length));
      index.append(btn);
    }
    entry("","All modules",matches);
    for (const app of new Set(matches.map(r=>r.app))) {
      index.append(el("div","pm-category",app));
      const appRows = matches.filter(r=>r.app===app);
      for (const key of new Set(appRows.map(group))) {
        const list = appRows.filter(r=>group(r)===key);
        entry(key,list[0].module,list);
      }
    }
    const visible = matches.filter(r=>!section || group(r)===section);
    $("title").textContent = section || "All modules";
    $("count").textContent = visible.filter(effective).length + " granted · " + visible.length + " pages";
    const list = $("list");
    list.replaceChildren();
    if (section && !personal && !query && filter === "all" && visible.some(r=>!r.reason)) {
      const bar = el("div", "d-flex flex-wrap gap-2 mb-3");
      const editable = visible.filter(r=>!r.reason);
      bar.append(button("Add standard views", "btn btn-sm btn-outline-primary", () => {
        for (const r of editable) if (!r.sensitive && (!live(r).length || base(r) && !base(r).sensitive)) setPage(r,"allow");
        draw();
      }));
      bar.append(button("Clear module", "btn btn-sm btn-outline-secondary", () => {
        const body = dialog("Clear " + editable[0].module + "?");
        body.append(el("p","","This clears editable pages and their actions in this module. You can review the changes before saving."));
        body.append(button("Clear module in draft", "btn btn-danger", () => {
          for (const r of editable) setPage(r,"deny");
          $("dialog").close(); draw();
        }));
      }));
      list.append(bar);
    }
    if (!visible.length) list.append(el("p","text-body-secondary","No matching pages. Try All modules or another filter."));
    let prev = "";
    for (const r of [...visible.filter(r=>!r.reason), ...visible.filter(r=>r.reason)]) {
      const key = r.reason ? "Unavailable pages" : group(r);
      if (key !== prev && (!section || r.reason)) list.append(el("h3","pm-category",key));
      prev = key;
      if (query && !r.reason && r.actions.some(a => a.label.toLowerCase().includes(query)) &&
          !r.label.toLowerCase().includes(query) && !expanded.has(r.key) && document.activeElement === $("search"))
        expanded.add(r.key);
      list.append(card(r));
    }
    $("status").textContent = dirty.length ? dirty.length + " pages with unsaved changes" : "No unsaved changes";
    $("reset").disabled = $("review").disabled = !dirty.length;
  }
  function dialog(title) {
    $("heading").textContent = title;
    $("body").replaceChildren();
    $("form").hidden = true;
    $("dialog").showModal();
    return $("body");
  }
  $("close").onclick = () => $("dialog").close();
  $("preview").onclick = () => {
    const body = dialog("Access preview");
    body.append(el("p","text-body-secondary","Proposed permissions only. Branch access, subscription and runtime checks still apply."));
    const active = rows.filter(effective);
    if (!active.length) body.append(el("p","","No available pages granted."));
    for (const r of active) {
      body.append(el("strong","",r.module+" · "+r.label),el("p","small",live(r).filter(on).map(a=>a.label).join(", ") || "Page access"));
    }
  };
  $("review").onclick = () => {
    const body = dialog("Review changes"), changes = {};
    for (const row of rows.filter(changed)) {
      body.append(el("h3","h6 mt-3",row.module+" · "+row.label));
      if (row.exceptions.length) body.append(el("p","pm-warning","Exceptions remain · "+row.exceptions.join(" • ")));
      for (const a of items(row).filter(a=>get(a)!==a.value))
        body.append(el("div","small py-1",(a===row?"Page access":a.label)+" · "+a.value+" → "+get(a)));
      changes[row.key] = Object.fromEntries([row,...live(row)].map(a=>[a.key,get(a)]));
    }
    $("changes").value = JSON.stringify(changes);
    $("form").hidden = false;
  };
  $("form").onsubmit = () => {saving=true;};
  $("reset").onclick = async () => {
    if (await window.aesConfirm({
      title: "Discard permission changes?", label: "Discard changes", danger: true,
      message: "All unsaved page and action changes will be lost. Saved permissions will stay the same.",
      icon: "fa-rotate-left", trigger: $("reset")
    })) {
      for (const r of rows) for (const a of items(r)) values.set(a.key,a.value);
      draw();
    }
  };
  if (!personal) $("presets").onclick = () => {
    const body = dialog("Add permissions");
    body.append(el("p","small","Templates add basic access to available pages. Copy adds standard actions only. Review sensitive permissions separately. Existing selections stay in place."));
    const presets = {
      "Sales clerk":["dashboard.home","catalog.products","inventory.overview","sales.transactions","sales.held"],
      "Inventory staff":["catalog.products","inventory.overview","inventory.movements","inventory.expiry"],
      "Branch overview":["dashboard.home","catalog.products","inventory.overview","inventory.movements","sales.transactions"]
    };
    function add(label,keys,copy=false) {
      const targets = rows.filter(r=>keys.includes(r.key) && !r.reason && !r.sensitive &&
        (!live(r).length || base(r) && !base(r).sensitive && (!copy || keys.includes(base(r).key))));
      const btn = button(label+" · "+targets.length+" pages","btn btn-outline-primary w-100 mb-2 text-start",()=>{
        for (const r of targets) {
          setPage(r,"allow");
          if (copy) for (const a of live(r)) if (!a.sensitive && !a.requires && keys.includes(a.key)) values.set(a.key,"allow");
        }
        $("dialog").close(); section=""; $("filter").value="changed"; $("search").value=""; draw();
      });
      btn.disabled = !targets.length;
      body.append(btn);
    }
    for (const [label,keys] of Object.entries(presets)) add(label,keys);
    if (sources.length) body.append(el("div","pm-category","Copy from a position"));
    for (const src of sources) add(src.label,src.keys,true);
  };
  $("search").oninput = $("filter").onchange = () => {section="";draw();};
  window.addEventListener("beforeunload",e=>{
    if (!saving && rows.some(changed)) { e.preventDefault(); e.returnValue=""; }
  });
  draw();
})();
