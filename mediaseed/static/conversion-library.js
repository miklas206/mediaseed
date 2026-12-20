/* Deliberately separate discovery from starting conversions. */
(() => {
  const $ = (key) => document.getElementById("cl-" + key);
  const panel = document.getElementById("conversion-library-panel"),
    page = document.getElementById("conversions");
  const visible = () => !panel.hidden && !page.hidden;
  const mutate = () => typeof appRole !== "undefined" && appRole !== "viewer";
  const selected = new Map();
  const dialog = $("dialog");
  const { setText, destinationNotice, feedback } = MediaSeedConversionOptions;
  const service = "conversions/library";
  let view = "remaining",
    index = 1,
    seq = 0,
    busy = false,
    queueing = false,
    timer,
    searchTimer,
    pickerTimer,
    current,
    previous,
    account;
  const option = (value, label) =>
    Object.assign(element("option", label), { value });
  const button = (label, action) => {
    const b = element("button", label);
    b.type = "button";
    b.onclick = async () => {
      if (!b.disabled) await action();
    };
    return b;
  };
  const empty = {
    remaining: "No remaining videos here.",
    skipped: "No skipped videos here.",
    queued: "No pending jobs here.",
    complete: "No completed conversions here.",
  };
  const labels = {
    remaining: "Remaining files",
    skipped: "Skipped",
    queued: "In queue",
    complete: "Converted",
  };
  const skipLabels = {
    file: "Skip file",
    series: "Skip series",
    folder: "Skip folder",
  };
  const local = () => $("location").value;
  const bitrate = (value) =>
    value
      ? new Intl.NumberFormat(locale(), { maximumFractionDigits: 2 }).format(
          value / 1000000,
        ) + " Mbit/s"
      : "—";
  let queueError = "";
  function flash(error) {
    if (dialog.open) {
      queueError = t(error.message);
      feedback($("why"), queueError);
    } else showNotification(t(error.message));
  }
  let sharedSelection = "";
  function select() {
    const names = JSON.stringify([...selected.keys()]);
    if (sharedSelection !== names) $("share").checked = false;
    sharedSelection = names;
    const hide = view !== "remaining" || !mutate() || !selected.size;
    if (hide && dialog.open) dialog.close();
    $("selection").hidden = hide;
    $("pick-link").hidden = hide;
    const label = t(selected.size === 1 ? "1 selected" : "{count} selected", {
      count: selected.size,
    });
    setText($("selected"), label);
    setText($("review-title"), label);
    $("batch").setAttribute("aria-busy", String(queueing));
    for (const key of ["rate", "tag", "output", "back"]) $(key).disabled = busy;
    setText(
      $("enqueue"),
      queueing
        ? t("Checking selected files…")
        : t("Queue selected ({0})", { 0: selected.size }),
    );
    const pc = $("pc").value;
    $("share").required = Boolean(pc) && selected.size > 0;
    $("pc").disabled = $("share").disabled = busy;
    const blocked =
      destinationNotice($("output")) ||
      (!pc && !current?.ready
        ? t(current?.reason || "Conversion worker unavailable")
        : "");
    $("ready").hidden = view !== "remaining" || !mutate() || !blocked;
    setText($("ready"), blocked);
    setText(
      $("why"),
      blocked ||
        queueError ||
        (pc && $("pc").selectedOptions[0]?.disabled
          ? t("PC removed. Choose again.")
          : pc && !$("share").checked
            ? t("Allow file transfer to the selected PC to continue.")
            : ""),
    );
    $("enqueue").disabled =
      busy ||
      (pc
        ? !$("share").checked || $("pc").selectedOptions[0].disabled
        : !current?.ready) ||
      !mutate() ||
      !selected.size ||
      !$("output").value ||
      selected.size > 25;
    $("clear").disabled = !selected.size || busy;
    $("pick-link").disabled = busy;
    let checked = 0;
    const boxes = $("rows").querySelectorAll("input[type=checkbox]");
    for (const box of boxes) {
      box.checked = selected.has(box.value);
      box.disabled = busy || (!box.checked && selected.size >= 25);
      if (box.checked) checked++;
    }
    $("all").checked = !!checked && checked === Math.min(boxes.length, 25);
    $("all").indeterminate = checked > 0 && !$("all").checked;
    $("all").disabled =
      !boxes.length || busy || (!checked && selected.size >= 25);
    for (const tab of $("counts").children) tab.disabled = busy;
  }
  async function write(kind, body, after) {
    if (busy || !mutate()) return;
    const location = local();
    busy = true;
    queueing = kind === "queue";
    queueError = "";
    let problem;
    seq++;
    clearTimeout(timer);
    $("scan").disabled = $("location").disabled = true;
    select();
    try {
      const out = await api(service + "/" + kind, { location, ...body });
      if (location === local() && visible()) after?.(out);
    } catch (e) {
      problem = e;
    } finally {
      queueing = false;
      busy = false;
      $("location").disabled = false;
      if (visible()) {
        await refresh();
        if (problem) flash(problem);
        if (kind === "queue" && view === "queued") {
          const tab = $("counts").querySelector('[data-state="queued"]');
          tab.focus({ preventScroll: true });
          $("report").scrollIntoView({ block: "start" });
        }
      }
    }
  }
  function restore(rule) {
    return button(t("Include again"), () =>
      write("restore", { rule: rule.id }, () =>
        showNotification(t("Skip rule removed"), "success"),
      ),
    );
  }
  function showSkips(row, open) {
    row.querySelector(".cl-skip").setAttribute("aria-expanded", String(open));
    row.querySelector(".cl-skip-options").hidden = !open;
  }
  function card(row) {
    const el = element("article", undefined, "cl-row");
    el.dataset.item = row.id;
    const text = element("div", undefined, "cl-description");
    const title = MediaSeedFilms.label(row.film, row.name.split("/").pop());
    const info = row.header;
    const meta = element("div", undefined, "cl-metadata");
    meta.append(element("span", bytes(row.bytes)));
    if (info?.codec)
      meta.append(
        element(
          "span",
          [info.codec.toUpperCase(), info.height ? info.height + "p" : ""].join(
            " ",
          ),
        ),
      );
    if (info?.totalBps) {
      meta.append(
        element("span", t("Total {0}", { 0: bitrate(info.totalBps) })),
      );
      if (info.videoBps)
        meta.append(
          element("span", t("Video {0}", { 0: bitrate(info.videoBps) })),
        );
    } else
      meta.append(
        element(
          "span",
          t(info ? "Bitrate unavailable" : "Waiting for measurement"),
        ),
      );
    if (view === "remaining" && mutate()) {
      const label = element("label", undefined, "cl-pick");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.value = row.id;
      checkbox.onchange = () => {
        checkbox.checked
          ? selected.set(row.id, row)
          : selected.delete(row.id);
        select();
      };
      label.append(checkbox, title);
      text.append(label);
    } else text.append(title);
    if (row.film) {
      const file = element("details", undefined, "cl-file");
      file.append(element("summary", t("File name")), element("p", row.name, "conversion-path muted"));
      MediaSeedFilms.credit(file, row.film);
      text.append(meta, file);
    } else {
      if (row.folder) text.append(element("small", row.folder, "muted"));
      text.append(meta);
    }
    el.append(text);
    // Keep the primary row and its focus target stationary when the file actions open.
    let details;
    if (view === "remaining" && mutate()) {
      details = element("div", undefined, "cl-skip-options");
      details.id = "cl-skip-" + row.id;
      details.setAttribute("role", "group");
      details.setAttribute("aria-label", t("Skip…") + " " + row.name);
      const toggle = button(t("Skip…"), () => showSkips(el, details.hidden));
      toggle.setAttribute("aria-controls", details.id);
      toggle.className = "cl-skip";
      el.append(toggle);
      el.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !details.hidden) {
          event.preventDefault();
          showSkips(el, false);
          toggle.focus();
        }
      });
      for (const kind of ["file", "series", "folder"]) {
        if (kind !== "file" && !row[kind]) continue;
        const description =
          kind === "file" ? row.name.split("/").pop() : row[kind];
        const skip = button(t(skipLabels[kind]), async () => {
          if (busy) return;
          await write("skip", { item: row.id, kind }, (result) => {
            selected.clear();
            showNotification(
              result.changed === 1
                ? t("Skipped one file")
                : t("Skipped {0} files", { 0: result.changed }),
              "success",
            );
          });
        });
        skip.append(element("small", description));
        details.append(skip);
      }
    } else if (view === "skipped" && row.rule) {
      text.append(
        element(
          "small",
          t(skipLabels[row.rule.kind]) + " · " + row.rule.label,
          "muted",
        ),
      );
      if (mutate()) el.append(restore(row.rule));
    } else if (view === "queued") {
      el.append(
        button(
          t(row.state === "failed" ? "Review failed job" : "View queue"),
          () => {
            if (row.state === "failed")
              window.dispatchEvent(new Event("conversion-review-failure"));
            else page.querySelector("[data-conversion-view=queue]").click();
          },
        ),
      );
    } else if (view === "complete")
      el.append(element("span", t("Converted"), "cl-done"));
    if (mutate() && view !== "queued") {
      const subtitles = button(t("Subtitles"), () =>
        window.MediaSeedSubtitles.open(local(), row),
      );
      subtitles.className = "secondary cl-subtitles";
      el.append(subtitles);
    }
    if (details) {
      el.append(details);
      showSkips(el, false);
    }
    return el;
  }
  function render(data) {
    current = data;
    index = data.page;
    $("scan").hidden = !mutate();
    $("scan").disabled = busy || data.busy || !mutate();
    $("scan").textContent = t(data.scanning ? "Scanning…" : "Scan library");
    const status = [];
    if (data.failure) status.push(t(data.failure));
    if (data.scanning) status.push(t("Scanning…"));
    else if (data.at)
      status.push(
        t("Last scan {0}", {
          0: new Date(data.at * 1000).toLocaleString(locale()),
        }),
      );
    else
      status.push(
        t(
          mutate()
            ? "Choose a folder and scan it to see its videos."
            : "Ask an administrator to scan this library.",
        ),
      );
    if (data.folder) status.push(data.folder);
    if (data.counts.pending && !data.scanning)
      status.push(
        t("A scan was interrupted. Scan again to measure the remaining files."),
      );
    else if (data.counts.pending)
      status.push(t("{0} awaiting measurement", { 0: data.counts.pending }));
    if (data.counts.unknown)
      status.push(t("{0} without bitrate data", { 0: data.counts.unknown }));
    if (data.counts.failed)
      status.push(t("{0} jobs need attention", { 0: data.counts.failed }));
    if (data.issues)
      status.push(t("Some folders could not be read. Check access."));
    if (data.truncated)
      status.push(t("This list is incomplete. Scan a smaller subfolder."));
    $("status").textContent = status.join(" · ");
    $("report").hidden = !data.at;
    $("source").classList.toggle("cl-scanned", Boolean(data.at));
    $("scan").classList.toggle("primary", !data.at);
    $("scan").setAttribute("aria-busy", String(Boolean(data.scanning)));
    for (const key of Object.keys(labels)) {
      const control = $("counts").querySelector('[data-state="' + key + '"]');
      control.setAttribute("aria-pressed", String(key === view));
      control.firstChild.textContent = t(labels[key]);
      control.lastChild.textContent = String(
        data.counts[key] + (key === "queued" ? data.counts.failed : 0),
      );
    }
    panel.querySelector(".cl-bulk").hidden = view !== "remaining" || !mutate();
    const signature = JSON.stringify([
      locale(),
      mutate(),
      data.rows,
      data.rules,
      view,
      data.page,
      data.pages,
      data.matches,
    ]);
    if (signature !== previous) {
      previous = signature;
      const rules = $("rules");
      rules.hidden = !data.rules.length || !mutate();
      const children = data.rules.map((rule) => {
        const item = element("div", undefined, "cl-row");
        item.append(
          element("span", t(skipLabels[rule.kind]) + " · " + rule.label),
          restore(rule),
        );
        return item;
      });
      rules.querySelector("div").replaceChildren(...children);
      const items = data.rows.map(card);
      if (!items.length)
        items.push(
          element(
            "p",
            t($("query").value ? "No files match the filter." : empty[view]),
            "muted",
          ),
        );
      const focus = document.activeElement;
      const old = focus?.closest("#cl-rows [data-item]");
      const open = new Set(
        [...$("rows").querySelectorAll('.cl-skip[aria-expanded="true"]')].map(
          (el) => el.parentElement.dataset.item,
        ),
      );
      const filesOpen = new Set(
        [...$("rows").querySelectorAll(".cl-file[open]")].map((el) => el.closest("[data-item]").dataset.item),
      );
      $("rows").replaceChildren(...items);
      for (const item of items) {
        const path = item.querySelector(".cl-file");
        if (path && filesOpen.has(item.dataset.item)) path.open = true;
        const skip = item.querySelector(".cl-skip");
        if (skip && open.has(item.dataset.item)) showSkips(item, true);
        if (old && old.dataset.item === item.dataset.item) {
          const controls = "button, input, summary";
          const index = [...old.querySelectorAll(controls)].indexOf(focus);
          const target = item.querySelectorAll(controls)[index];
          if (
            target?.tagName === focus.tagName &&
            target.textContent === focus.textContent
          )
            target.focus({ preventScroll: true });
        }
      }
      const pages = panel.querySelector(".cl-pages");
      pages.replaceChildren();
      if (data.pages > 1) {
        const jump = async (step) => {
          index += step;
          await refresh();
          $("report").scrollIntoView({ block: "start" });
        };
        const back = button(t("Previous"), () => jump(-1)),
          next = button(t("Next"), () => jump(1));
        back.disabled = index <= 1;
        next.disabled = index >= data.pages;
        pages.append(
          back,
          element("span", t("Page {0} of {1}", { 0: index, 1: data.pages })),
          next,
        );
      }
    }
    select();
  }
  async function refresh() {
    clearTimeout(timer);
    if (!visible() || busy || !local()) return;
    const id = ++seq;
    const params = new URLSearchParams({
      location: local(),
      view,
      query: $("query").value,
      order: $("sort").value,
      page: String(index),
    });
    try {
      const data = await api(service + "?" + params);
      if (id !== seq || !visible()) return;
      if (!current && data.folder) $("folder").value = data.folder;
      render(data);
      if (data.busy || data.counts.queued || (dialog.open && !data.ready))
        timer = setTimeout(refresh, data.busy ? 1800 : 5500);
    } catch (e) {
      if (id === seq) {
        if (dialog.open) dialog.close();
        $("report").hidden = true;
        $("scan").disabled = !mutate();
        $("status").textContent = t(e.message);
      }
    }
  }
  async function folders() {
    const location = local(),
      at = $("folder").value;
    const folder = at.includes("/") ? at.slice(0, at.lastIndexOf("/")) : "";
    $("subfolders").replaceChildren();
    if (!location) return;
    try {
      const out = await api(
        "storage/folders?" + new URLSearchParams({ location, folder }),
      );
      if (location === local() && at === $("folder").value)
        $("subfolders").replaceChildren(
          ...out.folders.map((f) =>
            option((folder ? folder + "/" : "") + f.name, f.name),
          ),
        );
    } catch {
      /* The user can type the relative path and see a specific validation error on scan. */
    }
  }
  async function open() {
    clearTimeout(timer);
    const id = ++seq;
    if (!visible()) {
      if (dialog.open) dialog.close();
      return;
    }
    if (account !== signedInScope) {
      current = null;
      previous = null;
      selected.clear();
      view = "remaining";
      index = 1;
      $("query").value = $("folder").value = "";
      $("location").replaceChildren();
      $("output").replaceChildren();
      $("tag").value = "MDTech";
      $("rate").value = "30";
      $("share").checked = false;
      if (dialog.open) dialog.close();
      $("report").hidden = true;
      account = signedInScope;
    }
    try {
      const storage = await api("storage");
      if (id !== seq || !visible()) return;
      const source = local(),
        dest = $("output").value;
      const sources = storage.locations.filter((x) => x.available);
      const targets = sources.filter((x) => x.writable);
      const choose = (el, rows, choices) => {
        el.replaceChildren(...rows.map((x) => option(x.id, t(x.label))));
        el.value =
          choices.find((id) => rows.some((r) => r.id === id)) ||
          rows[0]?.id ||
          "";
      };
      choose($("location"), sources, [
        source,
        "movies",
        "tv",
        storage.defaultLocation,
      ]);
      const output = $("output");
      const preferred =
        dest ||
        (targets.some((row) => row.id === "converted-movies")
          ? "converted-movies"
          : storage.defaultLocation);
      choose(output, targets, [preferred]);
      if (!preferred || !targets.some((row) => row.id === preferred)) {
        output.prepend(
          new Option(
            t(targets.length ? "Choose a library" : "No writable library"),
            "",
            true,
            true,
          ),
        );
        output.options[0].disabled = true;
      }
      if (!local())
        throw new Error(
          "No library folder is connected. Check storage in MediaHub.",
        );
      if (local() !== source) reset();
      else await refresh();
    } catch (e) {
      if (id === seq) {
        $("scan").disabled = true;
        $("report").hidden = true;
        $("status").textContent = t(e.message);
      }
    }
  }
  function reset() {
    previous = current = null;
    selected.clear();
    select();
    $("folder").value = $("query").value = "";
    view = "remaining";
    index = 1;
    $("report").hidden = true;
    $("status").textContent = t("Loading…");
    void refresh();
  }
  for (const key of Object.keys(labels)) {
    const control = button("", () => {
      if (busy || view === key) return;
      view = key;
      index = 1;
      selected.clear();
      select();
      return refresh();
    });
    control.dataset.state = key;
    control.append(element("span", t(labels[key])), element("b", "0"));
    $("counts").append(control);
  }
  document
    .getElementById("conversion-refresh")
    .addEventListener("click", () => {
      if (visible()) void open();
    });
  const quality = element("p", undefined, "muted");
  $("rate").closest(".cv-fields").after(quality);
  function compare() {
    const rate = Number($("rate").value);
    quality.textContent = MediaSeedConversionOptions.targetNote(rate, !!$("pc").value)
      + " " + t("All original audio, including Atmos, is kept.")
      + " " + t("All original tracks are preserved. TrueHD Atmos comes first, then original E-AC-3 Atmos if TrueHD Atmos is missing. For older players we reuse suitable AC-3 in the main language or add a lossy copy without Atmos. Mono and stereo keep their channel count.");
    const rows = [...selected.values()];
    $("review-list").querySelectorAll(".cv-quality").forEach((line, i) => {
      line.textContent = MediaSeedConversionOptions.qualityLine(rows[i]?.header, rate);
    });
  }
  $("rate").addEventListener("change", compare);
  $("pc").addEventListener("change", compare);
  $("pick-link").onclick = () => {
    if (busy || !mutate() || !selected.size || dialog.open || !visible())
      return;
    $("review").open = selected.size === 1;
    $("review-list").replaceChildren(
      ...Array.from(selected.values(), (row) => {
        const item = element("li", MediaSeedFilms.name(row.film, row.name));
        item.title = row.name;
        item.append(element("p", undefined, "cv-quality"));
        return item;
      }),
    );
    $("share").checked = false;
    select();
    compare();
    dialog.showModal();
    dialog.scrollTop = 0;
    if (!current?.ready) void refresh();
  };
  $("back").onclick = () => dialog.close();
  dialog.addEventListener("cancel", (event) => {
    if (queueing) event.preventDefault();
  });
  dialog.addEventListener("close", () => {
    $("share").checked = false;
    queueError = "";
    $("review-list").replaceChildren();
    select();
  });
  $("location").onchange = reset;
  $("folder").onfocus = folders;
  $("folder").oninput = () => {
    clearTimeout(pickerTimer);
    pickerTimer = setTimeout(folders, 350);
  };
  $("batch").addEventListener("input", () => {
    if (queueError) {
      queueError = "";
      select();
    }
  });
  $("output").onchange = select;
  $("source").onsubmit = (event) => {
    event.preventDefault();
    const folder = $("folder").value.trim();
    void write("scan", { folder }, () => {
      selected.clear();
      index = 1;
      view = "remaining";
      $("query").value = "";
    });
  };
  $("pc").onchange = () => {
    $("share").checked = false;
    document.getElementById("pc-sharing").hidden = !$("pc").value;
    select();
  };
  $("share").onchange = select;
  $("batch").onsubmit = (event) => {
    event.preventDefault();
    if (!dialog.open || !visible() || $("enqueue").disabled) return;
    void write(
      "queue",
      {
        items: [...selected.keys()],
        pc: $("pc").value || null,
        destination: $("output").value,
        bitrate: Number($("rate").value),
        release_tag: $("tag").value,
      },
      (out) => {
        selected.clear();
        $("share").checked = false;
        dialog.close();
        view = "queued";
        index = 1;
        $("query").value = "";
        showNotification(
          out.queued === 1
            ? t("Added one file to the queue")
            : t("Added {0} files to the queue", { 0: out.queued }),
          "success",
        );
        window.dispatchEvent(new CustomEvent("conversion-refresh"));
      },
    );
  };
  $("query").oninput = () => {
    clearTimeout(searchTimer);
    index = 1;
    searchTimer = setTimeout(refresh, 200);
  };
  $("sort").onchange = () => {
    index = 1;
    void refresh();
  };
  $("all").onchange = () => {
    for (const row of current.rows) {
      if (!$("all").checked) selected.delete(row.id);
      else if (selected.size < 25) selected.set(row.id, row);
    }
    select();
  };
  $("clear").onclick = () => {
    const focus = $("rows").querySelector("input:checked") || $("all");
    selected.clear();
    select();
    focus.focus();
  };
  for (const target of [page, panel])
    new MutationObserver(open).observe(target, {
      attributes: true,
      attributeFilter: ["hidden"],
    });
  window.addEventListener("conversion-refresh", () => {
    if (visible()) void open();
  });
})();
