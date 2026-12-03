const listing = document.querySelector("[data-resource-form]");

if (listing) {
  const type = listing.elements.kind;
  const visibleFor = {
    care_instructions: ["reusable"],
    return_instructions: ["reusable"],
    fair_use_terms: ["subscription"],
    max_days: ["reusable", "subscription"],
    pickup_points: ["reusable", "exhaustible"],
  };

  function updateListingFields() {
    for (const [name, kinds] of Object.entries(visibleFor)) {
      const field = listing.querySelector(`[data-field="${name}"]`);
      field.hidden = !kinds.includes(type.value) && !field.querySelector(".errorlist");
    }
    listing.querySelector("[data-point-help]").hidden = type.value === "subscription";
  }

  type.addEventListener("change", updateListingFields);
  updateListingFields();
}
