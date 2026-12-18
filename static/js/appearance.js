(() => {
    const root = document.documentElement;
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    function apply() {
        const mode = root.dataset.displayMode;
        root.dataset.bsTheme = mode === "dark" || (mode === "system" && system.matches) ? "dark" : "light";
    }
    apply();
    const listenSystem = (fn) => system.addEventListener ? system.addEventListener("change", fn) : system.addListener(fn);
    listenSystem(apply);
    document.addEventListener("DOMContentLoaded", () => {
        let syncToggle = () => {};
        const form = document.getElementById("appearanceToggle");
        if (form) {
            const button = form.querySelector("button");
            const icon = button.querySelector("i");
            const status = form.querySelector('[role="status"]');
            const sync = () => {
                const dark = root.dataset.bsTheme === "dark";
                icon.className = "fa-solid " + (dark ? "fa-sun" : "fa-moon");
                button.title = dark ? "Switch to light mode" : "Switch to dark mode";
                button.setAttribute("aria-label", button.title);
            };
            sync();
            syncToggle = sync;
            listenSystem(sync);
            button.addEventListener("click", async () => {
                button.disabled = true;
                try {
                    const data = new FormData(form);
                    const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
                    data.set("action", "toggle");
                    data.set("mode", root.dataset.bsTheme === "dark" ? "light" : "dark");
                    const response = await fetch(form.action, {method: "POST", body: data, credentials: "same-origin", headers: {"X-CSRFToken": csrf, "Accept": "application/json"}});
                    if (!response.ok) throw new Error("Save failed");
                    const result = await response.json();
                    root.dataset.displayMode = result.mode;
                    apply();
                    sync();
                    const modeSelect = document.getElementById("appearanceMode");
                    if (modeSelect) modeSelect.value = result.mode;
                    root.dataset.palette = result.palette; 
                    const paletteSelect = document.getElementById("appearancePalette");
                    if (paletteSelect) paletteSelect.value = result.palette;
                    status.textContent = "Display mode saved.";
                } catch {
                    status.textContent = "Unable to save display mode.";
                    window.alert("Unable to save display mode. Please try again.");
                } finally {
                    button.disabled = false;
                }
            });
        }
        const palette = document.getElementById("appearancePalette");
        const mode = document.getElementById("appearanceMode");
        if (palette && mode) {
            const preview = () => {
                root.dataset.palette = palette.value;
                root.dataset.displayMode = mode.value;
                apply();
                syncToggle();
            };
            palette.addEventListener("change", preview);
            mode.addEventListener("change", preview);
        }
    });
})();
