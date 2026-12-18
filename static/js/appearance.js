(() => {
    const root = document.documentElement;
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    function apply() {
        const mode = root.dataset.displayMode;
        root.dataset.bsTheme = mode === "dark" || (mode === "system" && system.matches) ? "dark" : "light";
    }
    apply();
    system.addEventListener("change", apply);
    document.addEventListener("DOMContentLoaded", () => {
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
            system.addEventListener("change", sync);
            button.addEventListener("click", async () => {
                button.disabled = true;
                try {
                    const data = new FormData(form);
                    data.set("action", "toggle");
                    data.set("mode", root.dataset.bsTheme === "dark" ? "light" : "dark");
                    const response = await fetch(form.action, {method: "POST", body: data, credentials: "same-origin"});
                    if (!response.ok) throw new Error("Save failed");
                    const result = await response.json();
                    root.dataset.displayMode = result.mode;
                    apply();
                    sync();
                    const modeSelect = document.getElementById("appearanceMode");
                    if (modeSelect) modeSelect.value = result.mode;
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
            };
            palette.addEventListener("change", preview);
            mode.addEventListener("change", preview);
        }
    });
})();
