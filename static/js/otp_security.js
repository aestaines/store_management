/* Profile OTP preference: UI only; authorization remains server-side. */
(() => {
    "use strict";

    document.querySelectorAll("[data-otp-security]").forEach((section) => {
        const toggle = section.querySelector("[data-otp-switch]");
        const confirmation = section.querySelector("[data-otp-confirmation]");
        const cancel = section.querySelector("[data-otp-cancel]");
        const password = section.querySelector("#otp-current-password");

        if (!toggle || !confirmation || !cancel || !password) {
            return;
        }

        if (toggle.dataset.editable !== "true") {
            return;
        }

        const saved = toggle.dataset.saved === "true";

        function reset() {
            toggle.checked = saved;
            confirmation.hidden = true;
            password.value = "";
        }

        reset();

        toggle.disabled = false;
        cancel.classList.remove("d-none");

        toggle.addEventListener("change", () => {
            if (toggle.checked === saved) {
                reset();
                return;
            }

            confirmation.hidden = false;
            password.focus();
        });

        cancel.addEventListener("click", () => {
            reset();
            toggle.focus();
        });

        window.addEventListener("pageshow", (event) => {
            if (event.persisted) {
                reset();
            }
        });
    });
})();
