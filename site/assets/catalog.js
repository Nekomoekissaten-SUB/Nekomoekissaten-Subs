(() => {
  "use strict";

  const root = document.documentElement;
  const locales = JSON.parse(document.querySelector("#locales").textContent);
  const $ = (selector) => document.querySelector(selector);
  const all = (selector, parent = document) => Array.from(parent.querySelectorAll(selector));
  const fold = (text) => text.normalize("NFKC").toLowerCase();
  const has = (table, key) => Object.prototype.hasOwnProperty.call(table, key);
  const words = () => locales[root.lang];
  const sidebar = $("#sidebar");
  const mobileHead = $("#mobile-head");
  const main = $("#catalog");
  const toolbar = $(".toolbar");
  const drawerButton = $(".open-drawer");
  const backdrop = $(".backdrop");
  const inputs = all("[data-search]");
  const chips = $("[data-chips]");
  const results = all("[data-result-count]");
  const empty = $("[data-empty]");
  const resets = all("[data-reset]");
  const backTop = $(".back-top");
  const themeColor = $('meta[name="theme-color"]');
  const statusToggle = $("[data-show-status]");
  const statusOptions = $("#status-options");
  const partnerOptions = $("[data-partners]");
  const guide = $("#catalog-guide");
  const canShowGuide = typeof guide.showModal === "function";
  const mobile = matchMedia("(max-width: 59.999rem)");
  const systemDark = matchMedia("(prefers-color-scheme: dark)");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const nav = new Map(all(".nav-link").map(link => [link.hash.slice(1), link]));
  const partners = new Set();
  const families = all("[data-family]");
  const groups = all(".catalog-group").map(section => ({
    section,
    link: nav.get(section.id),
    count: section.querySelector("[data-group-count]"),
    entries: all(".entry", section).map(row => {
      const { status, statusGroup, hasSub, langType, collab } = row.dataset;
      if (collab) partners.add(collab);
      const aliasLines = all(".alias", row).map(cacheText);
      const duplicates = [row.dataset.duplicateJa, row.dataset.duplicateEn].filter(Boolean).map(fold);
      const titleButton = row.querySelector(".expand-toggle");
      const titleText = row.querySelector(".title-text");
      const variants = all(".sc, .tc", titleText);
      const titles = (variants.length ? variants : [titleText]).map(cacheText);
      return { row, status, statusGroup, hasSub, langType, collab, partnerName: fold(collab),
        titles, duplicates, aliasLines, titleButton, titleText };
    }),
  }));
  for (const partner of [...partners].sort()) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.option = "partner";
    button.value = button.textContent = partner;
    partnerOptions.append(button);
  }
  const buttons = all("[data-option]");
  const facets = ["group", "sub", "language", "production"];
  const preferences = { lang: root.lang, density: root.dataset.density === "single" ? "single" : "multi", theme: root.dataset.themeMode };
  let filters = readFilters();
  let showAllStatuses = filters.group === "all" && filters.status.size > 0;
  let visibleEntries = [];
  let pendingTitleMeasure;
  let pendingTitleClick;
  let guideOpener;
  let currentLink;
  let jump;
  let scrollOffset = 0;
  let observer;

  function cacheText(element) {
    const text = element.textContent;
    return { element, text, folded: fold(text), highlight: "" };
  }

  function foldedOffsets(text) {
    let normalized = "";
    let end = 0;
    const sources = [];
    for (const char of text) {
      const start = end;
      end += char.length;
      const next = text.slice(0, end).normalize("NFKC");
      let shared = 0;
      while (shared < normalized.length && normalized[shared] === next[shared]) shared++;
      // Appending a code point can rewrite the normalized suffix (e.g. ﾃ + ﾞ → デ).
      const span = [sources[shared]?.[0] ?? start, end];
      sources.length = shared;
      while (sources.length < next.length) sources.push(span);
      normalized = next;
    }
    const offsets = [];
    let index = 0;
    for (const char of normalized) {
      const start = sources[index][0];
      index += char.length;
      const span = [start, sources[index - 1][1]];
      const length = char.toLowerCase().length;
      for (let unit = 0; unit < length; unit++) offsets.push(span);
    }
    return offsets;
  }

  function renderHits(line, query) {
    const { element, text, folded } = line;
    const highlight = query && folded.includes(query) ? query : "";
    if (line.highlight === highlight) return;
    line.highlight = highlight;
    if (!highlight) {
      element.textContent = text;
      return;
    }

    const offsets = foldedOffsets(text);
    const ranges = [];
    for (let index = folded.indexOf(highlight); index !== -1; index = folded.indexOf(highlight, index + highlight.length)) {
      const start = offsets[index][0];
      const end = offsets[index + highlight.length - 1][1];
      const last = ranges[ranges.length - 1];
      if (last && start < last[1]) last[1] = Math.max(last[1], end);
      else ranges.push([start, end]);
    }
    const fragment = document.createDocumentFragment();
    let cursor = 0;
    for (const [start, end] of ranges) {
      if (start > cursor) fragment.append(text.slice(cursor, start));
      const mark = document.createElement("mark");
      mark.className = "hit";
      mark.textContent = text.slice(start, end);
      fragment.append(mark);
      cursor = end;
    }
    if (cursor < text.length) fragment.append(text.slice(cursor));
    element.replaceChildren(fragment);
  }

  function readFilters() {
    const params = new URLSearchParams(location.search);
    const state = { q: params.get("q") || "", status: new Set(), partner: new Set() };
    for (const key of facets) {
      const value = params.get(key);
      state[key] = has(words()[key], value) ? value : "all";
    }
    for (const status of params.getAll("status")) {
      if (has(words().status, status) && (state.group === "all" || words().status[status].group === state.group)) {
        state.status.add(status);
      }
    }
    if (state.production === "joint") {
      for (const partner of params.getAll("partner")) {
        if (partners.has(partner)) state.partner.add(partner);
      }
    }
    return state;
  }

  function writeFilters() {
    const url = new URL(location.href);
    for (const key of ["q", ...facets, "status", "partner"]) url.searchParams.delete(key);
    if (filters.q) url.searchParams.set("q", filters.q);
    for (const key of facets) {
      if (filters[key] !== "all") url.searchParams.set(key, filters[key]);
    }
    for (const key of ["status", "partner"]) {
      for (const value of filters[key]) url.searchParams.append(key, value);
    }
    if (url.href !== location.href) history.replaceState(history.state, "", url);
  }

  function updateButtons() {
    for (const button of buttons) {
      const key = button.dataset.option;
      const selected = preferences[key] ?? filters[key];
      const pressed = selected instanceof Set ? selected.has(button.value) : selected === button.value;
      button.setAttribute("aria-pressed", String(pressed));
      if (key === "status") button.hidden = filters.group !== "all" && button.dataset.statusGroup !== filters.group;
    }
    statusToggle.hidden = filters.group !== "all";
    statusToggle.setAttribute("aria-expanded", String(showAllStatuses));
    statusOptions.hidden = filters.group === "all" && !showAllStatuses;
    partnerOptions.hidden = filters.production !== "joint";
  }

  function renderChips() {
    const ui = words();
    const items = [];
    if (filters.q) items.push(["q", filters.q, filters.q]);
    for (const key of facets) {
      if (filters[key] !== "all" && !(key === "group" && filters.status.size)) {
        items.push([key, filters[key], ui[key][filters[key]]]);
      }
    }
    for (const value of filters.status) items.push(["status", value, ui.status[value].label]);
    for (const value of filters.partner) items.push(["partner", value, value]);
    const fragment = document.createDocumentFragment();
    for (const [key, value, label] of items) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.dataset.remove = key;
      chip.value = value;
      chip.textContent = label + " ×";
      chip.setAttribute("aria-label", ui.remove + " " + label);
      fragment.append(chip);
    }
    chips.replaceChildren(fragment);
    for (const reset of resets) reset.hidden = !items.length;
    const badge = drawerButton.querySelector("[data-active-count]");
    badge.hidden = !items.length;
    badge.textContent = items.length;
  }

  function queueTitleMeasure() {
    if (pendingTitleMeasure) return;
    pendingTitleMeasure = requestAnimationFrame(() => {
      pendingTitleMeasure = undefined;
      const single = preferences.density === "single";
      const overflows = el => el.scrollWidth > el.clientWidth;
      // Read every width before changing buttons so an entire filtered view uses one layout.
      const controls = visibleEntries.map(({ row, titleButton, titleText, aliasLines }) => {
        const expanded = row.classList.contains("expanded") || row.classList.contains("alias-hit");
        const enabled = expanded || overflows(titleText) || (single ? aliasLines.length > 0 : aliasLines.some(line => overflows(line.element)));
        return { titleButton, expanded, enabled };
      });
      for (const { titleButton, expanded, enabled } of controls) {
        titleButton.hidden = !enabled;
        titleButton.setAttribute("aria-expanded", String(expanded));
      }
    });
  }

  function toggleRow(row, button) {
    const expanded = button.getAttribute("aria-expanded") !== "true";
    row.classList.toggle("expanded", expanded);
    if (!expanded) row.classList.remove("alias-hit");
    button.setAttribute("aria-expanded", String(expanded));
    queueTitleMeasure();
  }

  function renderFilters() {
    clearTimeout(pendingTitleClick);
    const query = fold(filters.q.trim());
    const inactiveLanguage = root.lang === "zh-Hant" ? "sc" : "tc";
    for (const input of inputs) if (input.value !== filters.q) input.value = filters.q;
    visibleEntries = [];
    for (const group of groups) {
      let matches = 0;
      for (const entry of group.entries) {
        const { row, status, statusGroup, hasSub, langType, collab, titles, aliasLines } = entry;
        const titleMatch = !query || titles.some(title => title.folded.includes(query));
        const aliasHit = !titleMatch && aliasLines.some(alias => alias.folded.includes(query));
        const visible = (titleMatch || aliasHit || entry.duplicates.some(name => name.includes(query)) || entry.partnerName.includes(query))
          && (filters.group === "all" || filters.group === statusGroup)
          && (!filters.status.size || filters.status.has(status))
          && (filters.sub === "all" || filters.sub === hasSub)
          && (filters.language === "all" || filters.language === langType)
          && (filters.production === "all" || (filters.production === "joint") === Boolean(collab))
          && (!filters.partner.size || filters.partner.has(collab));
        row.hidden = !visible;
        row.classList.toggle("alias-hit", preferences.density === "single" && aliasHit);
        for (const title of titles) renderHits(title, visible && !title.element.classList.contains(inactiveLanguage) ? query : "");
        for (const alias of aliasLines) renderHits(alias, visible ? query : "");
        if (visible) {
          matches++;
          visibleEntries.push(entry);
        }
      }
      group.section.hidden = !matches;
      group.count.textContent = group.link.querySelector("small").textContent = matches;
      if (group.link.dataset.seasonName) group.link.title = group.link.dataset.seasonName + " · " + matches + " " + words().hits;
      group.link.setAttribute("aria-disabled", String(!matches));
      group.link.tabIndex = matches ? 0 : -1;
    }
    for (const family of families) family.hidden = !family.querySelector(".catalog-group:not([hidden])");
    const total = String(visibleEntries.length);
    for (const result of results) if (result.textContent !== total) result.textContent = total;
    empty.hidden = visibleEntries.length > 0;
    renderChips();
    updateButtons();
    queueTitleMeasure();
    syncLocation();
  }

  function selectFilter(key, value) {
    if (key === "status" || key === "partner") {
      const values = filters[key];
      if (values.has(value)) values.delete(value);
      else values.add(value);
    } else {
      filters[key] = value;
      if (key === "group") {
        filters.status.clear();
        showAllStatuses = false;
      }
      if (key === "production" && value !== "joint") filters.partner.clear();
    }
    renderFilters();
    writeFilters();
  }

  function applyTheme() {
    root.dataset.themeMode = preferences.theme;
    root.dataset.theme = preferences.theme === "auto" ? (systemDark.matches ? "dark" : "light") : preferences.theme;
    themeColor.content = getComputedStyle(root).getPropertyValue("--bg").trim();
  }

  function localize() {
    root.lang = preferences.lang;
    const ui = words();
    document.title = ui.heading + " · " + ui.brand;
    $("meta[name=description]").content = ui.intro;
    for (const input of inputs) input.placeholder = ui.search_hint;
    for (const el of all("[data-aria]")) el.setAttribute("aria-label", ui.aria[el.dataset.aria] ?? ui[el.dataset.aria]);
  }

  function setPreference(key, value) {
    if (preferences[key] === value) return;
    preferences[key] = value;
    try { localStorage.setItem("catalog-" + key, value); } catch { /* Keep the selection for this visit. */ }
    if (key === "lang") {
      const url = new URL(location.href);
      if (has(locales, url.searchParams.get("lang"))) {
        url.searchParams.set("lang", value);
        history.replaceState(history.state, "", url);
      }
      localize();
    }
    if (key === "theme") {
      applyTheme();
      updateButtons();
      return;
    }
    if (key === "density") {
      root.dataset.density = value;
      for (const row of all(".entry.expanded")) row.classList.remove("expanded");
    }
    renderFilters();
  }

  function setCurrent(link) {
    if (link !== currentLink) {
      currentLink?.removeAttribute("aria-current");
      currentLink = link;
      currentLink?.setAttribute("aria-current", "location");
    }
    if (!mobile.matches && link && sidebar.scrollHeight > sidebar.clientHeight) {
      const viewport = sidebar.getBoundingClientRect();
      const bounds = link.getBoundingClientRect();
      if (bounds.top < viewport.top) sidebar.scrollTop += bounds.top - viewport.top - 24;
      else if (bounds.bottom > viewport.bottom) sidebar.scrollTop += bounds.bottom - viewport.bottom + 24;
    }
  }

  function atPageEnd() {
    return window.scrollY > 0 && Math.ceil(window.scrollY + innerHeight) >= root.scrollHeight;
  }

  function syncScrollChrome() {
    // Sticky positioning can settle a fraction of a pixel below the viewport top.
    toolbar.classList.toggle("stuck", !mobile.matches && window.scrollY > 0 && toolbar.getBoundingClientRect().top <= 1);
    backTop.hidden = window.scrollY < 480;
    // The final group may never cross the observer's band on a short screen.
    if (window.scrollY === 0 || atPageEnd()) syncLocation();
  }

  function syncLocation() {
    // Near the footer a short group may not reach the top of the viewport.
    // Keep the explicit destination current until the reader scrolls away.
    if (jump && !jump.section.hidden && window.scrollY === jump.offset) return;
    jump = undefined;
    const visible = groups.filter(g => !g.section.hidden);
    const current = atPageEnd() ? visible[visible.length - 1] : visible.find(g => g.section.getBoundingClientRect().bottom > scrollOffset);
    setCurrent(current?.link);
  }

  function jumpTo(link) {
    const section = document.getElementById(link.hash.slice(1));
    if (mobile.matches) setDrawer(false, false);
    if (location.hash !== link.hash) history.pushState(history.state, "", link.hash);
    section.focus({ preventScroll: true });
    section.scrollIntoView({ block: "start" });
    jump = { section, offset: window.scrollY };
    setCurrent(link);
    if (!reducedMotion.matches) {
      if (section.classList.contains("jump-target")) {
        section.classList.remove("jump-target");
        void section.offsetWidth; // Restart the glow on a repeated jump to the same group.
      }
      section.classList.add("jump-target");
    }
  }

  function measureHeader() {
    scrollOffset = (mobile.matches ? mobileHead.offsetHeight : toolbar.offsetHeight) + 6;
    root.style.setProperty("--sticky-offset", scrollOffset + "px");
    observer?.disconnect();
    // A narrow band below the sticky header also tracks groups taller than the viewport.
    observer = new IntersectionObserver(syncLocation, {
      rootMargin: "-" + scrollOffset + "px 0px -" + Math.max(0, innerHeight - scrollOffset - 2) + "px 0px",
    });
    for (const group of groups) observer.observe(group.section);
    syncLocation();
    syncScrollChrome();
    queueTitleMeasure();
  }

  function setDrawer(open, restoreFocus = true) {
    if (open) root.classList.add("drawer-animated");
    root.classList.toggle("drawer-open", open);
    drawerButton.setAttribute("aria-expanded", String(open));
    backdrop.hidden = !open;
    main.inert = mobileHead.inert = open;
    sidebar.inert = mobile.matches && !open;
    if (open) {
      sidebar.setAttribute("role", "dialog");
      sidebar.setAttribute("aria-modal", "true");
      sidebar.querySelector(".close-drawer").focus();
    } else {
      sidebar.removeAttribute("aria-modal");
      sidebar.removeAttribute("role");
      if (restoreFocus && mobile.matches) drawerButton.focus();
    }
  }

  function searchInput() { return inputs.find(input => input.getClientRects().length); }

  if (canShowGuide) {
    for (const link of all("[data-guide-open]")) link.setAttribute("aria-haspopup", "dialog");
    guide.addEventListener("click", event => {
      // Keyboard clicks have no click count. A pointer can click at (0, 0).
      if (event.target !== guide || event.detail === 0) return;
      const rect = guide.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right
          || event.clientY < rect.top || event.clientY > rect.bottom) {
        guide.close();
      }
    });
    guide.addEventListener("close", () => {
      guideOpener?.querySelector(root.lang === "zh-Hant" ? ".tc" : ".sc").focus({ preventScroll: true });
      guideOpener = undefined;
    });
  }
  main.addEventListener("animationend", event => {
    if (event.animationName === "catalog-arrival") event.target.closest(".catalog-group").classList.remove("jump-target");
  });

  for (const input of inputs) input.addEventListener("input", () => {
    filters.q = input.value;
    renderFilters();
    writeFilters();
  });
  document.addEventListener("click", event => {
    clearTimeout(pendingTitleClick);
    const button = event.target.closest("button");
    if (button?.hasAttribute("data-option")) {
      const { option } = button.dataset;
      if (has(preferences, option)) setPreference(option, button.value);
      else selectFilter(option, button.value);
    } else if (button === statusToggle) {
      showAllStatuses = !showAllStatuses;
      updateButtons();
    } else if (button?.matches(".expand-toggle")) {
      toggleRow(button.closest(".entry"), button);
    } else if (event.target.closest(".title-text")) {
      const row = event.target.closest(".entry");
      const toggle = row.querySelector(".expand-toggle");
      if (toggle.hidden || event.detail !== 1 || window.getSelection()?.toString()) return;
      // The first click of a word selection has no selection yet.
      pendingTitleClick = setTimeout(() => {
        if (!row.hidden && !toggle.hidden && !window.getSelection()?.toString()) toggleRow(row, toggle);
      }, 500);
    } else if (button === backTop) {
      window.scrollTo({ top: 0, behavior: "auto" });
      main.focus({ preventScroll: true });
    } else if (button?.matches("[data-remove], [data-reset]")) {
      if (button.hasAttribute("data-reset")) {
        filters.q = "";
        for (const key of facets) filters[key] = "all";
        filters.status.clear();
        filters.partner.clear();
        showAllStatuses = false;
      } else {
        const key = button.dataset.remove;
        if (filters[key] instanceof Set) filters[key].delete(button.value);
        else filters[key] = key === "q" ? "" : "all";
        if (key === "production") filters.partner.clear();
      }
      renderFilters();
      writeFilters();
      const focusTarget = sidebar.contains(button) ? sidebar.querySelector('[data-option="group"][value="all"]')
        : chips.firstElementChild ?? searchInput();
      focusTarget?.focus({ preventScroll: true });
    } else if (button === drawerButton) setDrawer(true);
    else if (button?.matches(".close-drawer") || event.target === backdrop) setDrawer(false);
    else {
      const link = event.target.closest("a");
      if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (link.matches(".nav-link")) {
        event.preventDefault();
        if (link.getAttribute("aria-disabled") !== "true") jumpTo(link);
      } else if (canShowGuide && link.hasAttribute("data-guide-open")) {
        event.preventDefault();
        guideOpener = link.parentElement;
        guide.showModal();
      }
    }
  });
  document.addEventListener("keydown", event => {
    if (guide.open || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    const open = root.classList.contains("drawer-open");
    if (event.key === "Escape" && open) { event.preventDefault(); setDrawer(false); }
    else if (event.key === "Escape" && filters.q) {
      event.preventDefault();
      filters.q = "";
      renderFilters();
      writeFilters();
    } else if (event.key === "/" && !event.target.matches("input, textarea, [contenteditable=true]")) {
      event.preventDefault();
      if (open) setDrawer(false, false);
      searchInput().focus();
    } else if (event.key === "Tab" && open) {
      const focusable = all('button:not([disabled]), a:not([tabindex="-1"])', sidebar).filter(el => el.getClientRects().length);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });
  window.addEventListener("popstate", () => {
    jump = undefined;
    filters = readFilters();
    showAllStatuses = filters.group === "all" && filters.status.size > 0;
    const requested = new URLSearchParams(location.search).get("lang");
    if (has(locales, requested)) {
      preferences.lang = requested;
      localize();
    }
    renderFilters();
  });
  systemDark.addEventListener("change", applyTheme);
  mobile.addEventListener("change", () => setDrawer(false, false));
  window.addEventListener("resize", measureHeader);
  window.addEventListener("scroll", syncScrollChrome, { passive: true });
  localize();
  renderFilters();
  root.classList.add("enhanced");
  setDrawer(false, false);
  const resize = new ResizeObserver(measureHeader);
  resize.observe(toolbar);
  resize.observe(mobileHead);
  document.fonts?.ready.then(queueTitleMeasure);
  measureHeader();
})();
