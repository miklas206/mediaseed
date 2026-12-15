/* Deliberately separate discovery from starting conversions. */
(() => {
  const $ = (key) => document.getElementById("cl-" + key);
  const panel = document.getElementById("conversion-library-panel"),
    page = document.getElementById("conversions");
  const visible = () => !panel.hidden && !page.hidden;
  const mutate = () => typeof appRole !== "undefined" && appRole !== "viewer";
  const selected = new Set();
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
  function flash(error) {
    showNotification(t(error.message));
  }
  let sharedSelection = "";
  function select() {
    const names = JSON.stringify([...selected]);
    if (sharedSelection !== names) $("share").checked = false;
    sharedSelection = names;
    $("batch").hidden = view !== "remaining" || !mutate() || !selected.size;
    $("clear").hidden = selected.size === 0;
    $("pick-link").hidden = !selected.size;
    $("pick-link").textContent = t("Queue settings ({0})", {
      0: selected.size,
    });
    $("batch").setAttribute("aria-busy", String(queueing));
    $("enqueue").textContent = queueing
      ? t("Checking selected files…")
      : t("Queue selected ({0})", { 0: selected.size });
    const pc = $("pc").value;
    $("share").required = Boolean(pc) && selected.size > 0;
    $("pc").disabled = $("share").disabled = busy;
    $("ready").hidden =
      view !== "remaining" ||
      !mutate() ||
      ((pc || current?.ready) && !!$("output").value);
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
    let checked = 0;
    const boxes = $("rows").querySelectorAll("input[type=checkbox]");
    for (const box of boxes) {
      box.checked = selected.has(box.value);
      box.disabled = busy || (!box.checked && selected.size >= 25);
      if (box.checked) checked++;
    }
    $("all").checked = !!checked && checked === Math.min(boxes.length, 25);
    $("all").indeterminate = checked > 0 && !$("all").checked;
    $("all").disabled = !boxes.length || busy;
  }
  async function write(kind, body, after) {
    if (busy || !mutate()) return;
    const location = local();
    busy = true;
    queueing = kind === "queue";
    seq++;
    clearTimeout(timer);
    $("scan").disabled = $("location").disabled = true;
    select();
    try {
      const out = await api(service + "/" + kind, { location, ...body });
      if (location === local() && visible()) after?.(out);
    } catch (e) {
      flash(e);
    } finally {
      queueing = false;
      busy = false;
      $("location").disabled = false;
      if (visible()) await refresh();
    }
  }
  function restore(rule) {
    return button(t("Include again"), () =>
      write("restore", { rule: rule.id }, () =>
        showNotification(t("Skip rule removed"), "success"),
      ),
    );
  }
  function card(row) {
    const el = element("article", undefined, "cl-row");
    const text = element("div", undefined, "cl-description");
    const title = element("strong", row.name.split("/").pop());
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
        checkbox.checked ? selected.add(row.id) : selected.delete(row.id);
        select();
      };
      label.append(checkbox, title);
      text.append(label);
    } else text.append(title);
    if (row.folder) text.append(element("small", row.folder, "muted"));
    text.append(meta);
    el.append(text);
    if (view === "remaining" && mutate()) {
      const details = element("details", undefined, "cl-skip");
      details.append(element("summary", t("Skip…")));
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
      el.append(details);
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
          () => page.querySelector("[data-conversion-view=queue]").click(),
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
    return el;
  }
  function render(data) {
    current = data;
    index = data.page;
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
    for (const key of Object.keys(labels)) {
      const control = $("counts").querySelector('[data-state="' + key + '"]');
      control.setAttribute("aria-pressed", String(key === view));
      control.firstChild.textContent = t(labels[key]);
      control.lastChild.textContent = String(
        data.counts[key] + (key === "queued" ? data.counts.failed : 0),
      );
    }
    panel.querySelector(".cl-bulk").hidden = view !== "remaining" || !mutate();
    $("ready").textContent = t(
      data.reason || "Choose a writable output library",
    );
    const signature = JSON.stringify([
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
      $("rows").replaceChildren(...items);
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
      if (data.busy || data.counts.queued)
        timer = setTimeout(refresh, data.busy ? 1800 : 5500);
    } catch (e) {
      if (id === seq) {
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
    if (!visible()) return;
    if (account !== signedInScope) {
      current = null;
      previous = null;
      selected.clear();
      view = "remaining";
      index = 1;
      $("query").value = $("folder").value = "";
      $("location").replaceChildren();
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
      choose($("output"), targets, [
        dest,
        "converted-movies",
        storage.defaultLocation,
      ]);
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
    $("folder").value = $("query").value = "";
    view = "remaining";
    index = 1;
    $("report").hidden = true;
    $("status").textContent = t("Loading…");
    void refresh();
  }
  for (const key of Object.keys(labels)) {
    const control = button("", () => {
      view = key;
      index = 1;
      selected.clear();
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
  $("pick-link").onclick = () => {
    $("batch").scrollIntoView({ block: "start" });
    $("output").focus({ preventScroll: true });
  };
  $("location").onchange = reset;
  $("folder").onfocus = folders;
  $("folder").oninput = () => {
    clearTimeout(pickerTimer);
    pickerTimer = setTimeout(folders, 350);
  };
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
    if ($("enqueue").disabled) return;
    void write(
      "queue",
      {
        items: [...selected],
        pc: $("pc").value || null,
        destination: $("output").value,
        bitrate: Number($("rate").value),
        release_tag: $("tag").value,
      },
      (out) => {
        selected.clear();
        $("share").checked = false;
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
      else if (selected.size < 25) selected.add(row.id);
    }
    select();
  };
  $("clear").onclick = () => {
    selected.clear();
    select();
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
