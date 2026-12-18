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
