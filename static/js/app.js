(function () {
  "use strict";

  // Settings page: toggle coordinate vs city input sections cleanly.
  const modeSelect = document.getElementById("location-mode");
  const coordsSection = document.getElementById("coords-fields");
  const citySection = document.getElementById("city-fields");

  function syncLocationFields() {
    if (!modeSelect || !coordsSection || !citySection) return;
    const isCoords = modeSelect.value === "coords";
    coordsSection.classList.toggle("hidden", !isCoords);
    citySection.classList.toggle("hidden", isCoords);
  }

  if (modeSelect) {
    modeSelect.addEventListener("change", syncLocationFields);
    syncLocationFields();
  }

  // Mobile quick profile switcher.
  const mobileSwitch = document.getElementById("mobile-user-switch");
  if (mobileSwitch) {
    mobileSwitch.addEventListener("change", function () {
      if (this.value) {
        window.location.href = this.value;
      }
    });
  }

  // Date picker auto-submit.
  const dateInput = document.getElementById("prayer-date-input");
  if (dateInput && dateInput.form) {
    dateInput.addEventListener("change", function () {
      dateInput.form.submit();
    });
  }

  // Quote-safe confirmation for deleting a profile inside /settings.
  document.querySelectorAll(".js-confirm-delete").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const name = form.dataset.confirmName || "this profile";
      if (!window.confirm("Permanently delete " + name + " and all their prayer history?")) {
        event.preventDefault();
      }
    });
  });
})();
