// Searchable select: gives a native <select> a dropdown with a search box
// inside it. Markup comes from templates/partials/searchable_select.html.
//
// The native select stays in the form, hidden, and is what gets submitted, so
// the server receives exactly what it received from the plain select.
(() => {
  // Fold spelling variants so a query finds a name however it was typed:
  // diacritics and tatweel are dropped, the hamza forms of alef become a bare
  // alef, taa marbuta becomes haa, alef maqsura and the Persian yeh become yeh,
  // and Arabic-Indic digits become ASCII digits (project codes use ASCII).
  const fold = (text) => (text || "")
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "")
    .replace(/[\u0622\u0623\u0625\u0671]/g, "\u0627")
    .replace(/\u0629/g, "\u0647")
    .replace(/[\u0649\u06CC]/g, "\u064A")
    .replace(/[\u0660-\u0669\u06F0-\u06F9]/g, (digit) => {
      const code = digit.charCodeAt(0);
      return String(code - (code >= 0x06F0 ? 0x06F0 : 0x0660));
    })
    .replace(/\s+/g, " ")
    .trim();

  function enhance(root) {
    const select = root.querySelector("select");
    const trigger = root.querySelector("[data-ss-trigger]");
    const label = root.querySelector("[data-ss-label]");
    const panel = root.querySelector("[data-ss-panel]");
    const search = root.querySelector("[data-ss-search]");
    const list = root.querySelector("[data-ss-list]");
    const empty = root.querySelector("[data-ss-empty]");
    const required = root.querySelector("[data-ss-required]");
    const template = root.querySelector("template[data-ss-option]");
    if (!select || !trigger || !panel || !template) return;

    const placeholder = [...select.options].find((option) => option.value === "");
    const items = [...select.options]
      .filter((option) => option.value !== "")
      .map((option, index) => {
        const row = template.content.firstElementChild.cloneNode(true);
        const code = option.dataset.code || "";
        row.id = `${select.id}_option_${index}`;
        row.querySelector("[data-ss-option-label]").textContent = option.text;
        row.querySelector("[data-ss-option-code]").textContent = code;
        list.append(row);
        return { option, row, haystack: fold(`${option.text} ${code}`) };
      });
    let visible = items;
    let active = -1;

    const isOpen = () => !panel.hidden;

    const render = () => {
      const chosen = select.selectedOptions[0];
      const hasValue = Boolean(chosen && chosen.value);
      label.textContent = hasValue ? chosen.text : (placeholder ? placeholder.text : "");
      label.classList.toggle("opacity-60", !hasValue);
      items.forEach(({ option, row }) => {
        row.setAttribute("aria-selected", String(option.selected));
      });
    };

    // Scroll the list only: scrollIntoView would also move the page, sideways
    // too on a narrow screen whose navbar overflows
    const keepInList = (row) => {
      const top = row.offsetTop - list.offsetTop;
      if (top < list.scrollTop) {
        list.scrollTop = top;
      } else if (top + row.offsetHeight > list.scrollTop + list.clientHeight) {
        list.scrollTop = top + row.offsetHeight - list.clientHeight;
      }
    };

    const setActive = (index) => {
      if (active >= 0 && visible[active]) delete visible[active].row.dataset.active;
      active = index;
      const item = visible[active];
      if (item) {
        item.row.dataset.active = "";
        keepInList(item.row);
        search.setAttribute("aria-activedescendant", item.row.id);
      } else {
        search.removeAttribute("aria-activedescendant");
      }
    };

    const filter = (query) => {
      const terms = fold(query).split(" ").filter(Boolean);
      if (active >= 0 && visible[active]) delete visible[active].row.dataset.active;
      active = -1;
      visible = items.filter((item) => {
        const match = terms.every((term) => item.haystack.includes(term));
        item.row.hidden = !match;
        return match;
      });
      empty.hidden = visible.length > 0;
    };

    const open = (query = "") => {
      panel.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      search.value = query;
      filter(query);
      // Start on the current choice so the arrow keys move on from it
      const current = query ? -1 : visible.findIndex((item) => item.option.selected);
      setActive(current >= 0 ? current : (visible.length ? 0 : -1));
      search.focus({ preventScroll: true });
      // Bring a dropdown that opens below the fold into view, without ever
      // pushing the field itself off the top
      const box = panel.getBoundingClientRect();
      const fieldTop = trigger.getBoundingClientRect().top;
      if (box.bottom > window.innerHeight) {
        window.scrollBy(0, Math.max(0, Math.min(box.bottom - window.innerHeight + 8, fieldTop - 8)));
      }
    };

    const close = (refocus) => {
      if (!isOpen()) return;
      panel.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      if (refocus) trigger.focus();
    };

    const choose = (item) => {
      select.value = item.option.value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      trigger.classList.remove("select-error");
      if (required) required.hidden = true;
      render();
      close(true);
    };

    // Swap the native select for the button; point the label at the button
    select.hidden = true;
    trigger.hidden = false;
    const fieldLabel = root.querySelector(`label[for="${select.id}"]`);
    if (fieldLabel) fieldLabel.htmlFor = trigger.id;

    trigger.addEventListener("click", () => (isOpen() ? close(false) : open()));
    trigger.addEventListener("keydown", (event) => {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
        event.preventDefault();
        open();
      } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
        // Typing on the closed field starts a search with that character
        event.preventDefault();
        open(event.key);
      }
    });

    search.addEventListener("input", () => {
      filter(search.value);
      setActive(visible.length ? 0 : -1);
    });
    search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        if (visible.length) setActive(Math.min(active + 1, visible.length - 1));
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        if (visible.length) setActive(Math.max(active - 1, 0));
      } else if (event.key === "Enter") {
        // Never submit the form from the search box
        event.preventDefault();
        if (visible[active]) choose(visible[active]);
      } else if (event.key === "Escape") {
        event.preventDefault();
        close(true);
      } else if (event.key === "Tab") {
        close(false);
      }
    });

    // Keep focus in the search box while an option is pressed
    list.addEventListener("mousedown", (event) => event.preventDefault());
    list.addEventListener("click", (event) => {
      const row = event.target.closest("[role=option]");
      const item = row && items.find((candidate) => candidate.row === row);
      if (item) choose(item);
    });

    document.addEventListener("pointerdown", (event) => {
      if (!root.contains(event.target)) close(false);
    });

    // The hidden select cannot show the browser's own "required" bubble, so
    // the field shows its message itself
    select.addEventListener("invalid", (event) => {
      event.preventDefault();
      trigger.classList.add("select-error");
      if (required) required.hidden = false;
      if (select.form && select.form.querySelector(":invalid") === select) trigger.focus();
    });

    select.addEventListener("change", render);
    // A restored page (back button) may bring back an earlier choice
    window.addEventListener("pageshow", render);
    render();
  }

  document.querySelectorAll("[data-searchable-select]").forEach(enhance);
})();
