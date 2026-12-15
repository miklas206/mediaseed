/* The review dialog edits only cue bodies. Timing and filenames stay on the server. */
(() => {
  const $ = (name) => document.getElementById("sub-" + name);
  const dialog = $("dialog");
  if (!dialog) return;
  const root = "conversions/subtitles";
  const lang = { en: "English", da: "Danish", und: "Unknown language" };
  const language = (code) => (lang[code] ? t(lang[code]) : code.toUpperCase());
  const option = (value, text) =>
    Object.assign(element("option", text), { value });
  let choice,
    options,
    job,
    draft,
    user,
    timer,
    epoch = 0,
    busy = false;
  const current = (id) => dialog.open && epoch === id && user === signedInScope;
  function message(text) {
    $("feedback").textContent = text;
    $("feedback").hidden = !text;
    if (text) $("body").scrollTop = 0;
  }
  function status(text) {
    $("state").textContent = text;
    $("state").hidden = !text;
  }
  function reset() {
    clearTimeout(timer);
    ++epoch;
    busy = false;
    choice = options = job = draft = user = undefined;
    $("film").textContent = "";
    $("cues").replaceChildren();
    $("name").replaceChildren();
    $("track").replaceChildren();
    for (const field of ["review", "pick", "reload", "discard", "question"])
      $(field).hidden = true;
    message("");
    status("");
    $("body").removeAttribute("aria-busy");
  }
  async function action(run) {
    if (busy || !current(epoch)) return;
    busy = true;
    const id = epoch;
    $("body").setAttribute("aria-busy", "true");
    for (const input of $("cues").querySelectorAll("textarea"))
      input.readOnly = true;
    message("");
    try {
      await run(id);
    } catch (error) {
      if (current(id)) {
        message(t(error.message));
        $("reload").hidden = !job;
        $("discard").hidden = !job;
        status("");
      }
    } finally {
      if (current(id)) {
        busy = false;
        $("body").removeAttribute("aria-busy");
        for (const input of $("cues").querySelectorAll("textarea"))
          input.readOnly = draft?.phase === "saved";
      }
    }
  }
  function label(track) {
    const type =
      track.index === null
        ? t("External file")
        : t("Embedded track {0}", { 0: track.index });
    return [
      language(track.language),
      track.format.toUpperCase(),
      type,
      track.forced ? t("Forced subtitles") : "",
      track.title,
    ]
      .filter(Boolean)
      .join(" · ");
  }
  function picker() {
    const track = options.tracks.find((x) => x.id === $("track").value);
    if (!track) return;
    $("file").textContent = track.title;
    $("file").hidden = !track.title;
    const supported = ["und", "en", "da"].includes(track.language);
    const lang = $("lang");
    lang.disabled = track.language !== "und";
    if (lang.disabled) lang.value = track.language;
    const willTranslate = lang.value === "en" && $("output").value === "da";
    $("begin").disabled = !supported || (!options.model && willTranslate);
    $("begin").textContent = t(
      track.format === "pgs" ? "Read subtitle images" : "Prepare preview",
    );
    const help = [];
    if (!supported) help.push(t("Choose an English or Danish subtitle track."));
    else {
      if (track.language === "und")
        help.push(
          t("The source language is unknown. Check it before continuing."),
        );
      if (track.format === "pgs")
        help.push(t("Check the text against each image before translation."));
      if (willTranslate)
        help.push(
          options.model
            ? t(
                "The local model translates English to Danish. Check names and dialogue before saving.",
              )
            : t(
                "The local Danish language model is missing. Update MediaSeed to install it.",
              ),
        );
      else
        help.push(
          t(
            "The text stays in the source language. You can edit it in the preview.",
          ),
        );
    }
    $("info").textContent = help.join(" ");
  }
  function cue(item) {
    const entry = element("article", undefined, "sub-cue");
    const caption = element("div", undefined, "sub-line");
    caption.append(
      element("strong", String(item.number)),
      element("span", item.time, "muted"),
    );
    entry.append(caption);
    const content = element("div", undefined, "sub-columns");
    if (item.image) {
      const image = element("img");
      image.src = "data:image/png;base64," + item.image;
      image.alt = t("Subtitle image {0}", { 0: item.number });
      content.append(image);
    } else content.append(element("p", item.source, "sub-source"));
    const target = element(
      "label",
      draft.phase === "ocr"
        ? t("Recognized text")
        : t("Subtitle in {0}", {
            0: locale().startsWith("da")
              ? language(draft.dest).toLowerCase()
              : language(draft.dest),
          }),
    );
    const input = element("textarea");
    input.value = draft.phase === "ocr" ? item.source : item.text;
    input.dataset.number = String(item.number);
    input.dataset.original = input.value;
    input.lang = draft.phase === "ocr" ? draft.lang : draft.dest;
    input.rows = 2;
    input.maxLength = 2000;
    input.readOnly = draft.phase === "saved";
    input.oninput = () => {
      $("approve-check").checked = $("confirm").checked = false;
      check();
    };
    target.append(input);
    content.append(target);
    entry.append(content);
    return entry;
  }
  function check() {
    $("approve").disabled = !$("approve-check").checked;
    $("save").disabled =
      !$("confirm").checked ||
      !$("name").value ||
      $("name").selectedOptions[0]?.disabled;
  }
  function review(data) {
    const scan = data.phase === "ocr";
    const saved = data.phase === "saved";
    const finished = scan || saved || data.phase === "review";
    $("reload").hidden = true;
    $("discard").hidden = false;
    $("review").hidden = !finished;
    $("question").hidden = true;
    $("body").scrollTop = 0;
    if (!finished) {
      if (data.phase === "failed") {
        message(t(data.reason));
        status("");
        return;
      }
      status(
        t(
          data.phase === "reading"
            ? "Reading subtitles"
            : "Translating on the server",
        ) +
          " · " +
          data.progress +
          " %",
      );
      const progress = element("progress");
      progress.max = 100;
      progress.value = data.progress;
      $("state").append(
        progress,
        element(
          "p",
          t(
            "You can close this window. Reopen Subtitles on the same video to continue.",
          ),
          "muted",
        ),
      );
      timer = setTimeout(() => action((id) => load(id)), 1200);
      return;
    }
    status(saved ? t("Saved as {0}", { 0: data.saved }) : "");
    $("title").textContent = scan ? t("Check recognized text") : t("Preview");
    $("count").textContent =
      data.total === 1
        ? t("1 subtitle block")
        : t("{0} subtitle blocks", { 0: data.total });
    $("tip").textContent = label(data.track);
    $("cues").replaceChildren(...data.rows.map(cue));
    $("pages").hidden = data.pages <= 1;
    $("page").textContent = data.page + " / " + data.pages;
    $("next").disabled = data.page === data.pages;
    $("prev").disabled = data.page === 1;
    $("ocr").hidden = !scan;
    $("approve-check").checked = $("confirm").checked = false;
    $("destination").hidden = scan || saved;
    $("keep").hidden = saved;
    $("download").hidden = scan;
    $("approve").textContent =
      data.lang === data.dest
        ? t("Approve recognized text")
        : t("Approve and translate");
    if (data.outputs) {
      const names = data.outputs.map((row) =>
        Object.assign(
          option(
            String(Number(row.alternate)),
            row.name + (row.exists ? " · " + t("Already exists") : ""),
          ),
          { disabled: row.exists },
        ),
      );
      $("name").replaceChildren(...names);
      const first = names.find((x) => !x.disabled);
      if (first) $("name").value = first.value;
      $("name").disabled = $("confirm").disabled = !first;
      if (!first)
        message(
          t(
            "This subtitle already exists. Download the SRT or choose another output name.",
          ),
        );
    }
    check();
  }
  async function load(id, page = 1) {
    clearTimeout(timer);
    const data = await api(root + "/" + job + "?page=" + page);
    if (!current(id)) return;
    draft = data;
    review(data);
  }
  async function open(id) {
    status(t("Finding subtitle tracks…"));
    const data = await api(root + "/tracks", choice);
    if (!current(id)) return;
    options = data;
    if (data.draft) {
      job = data.draft;
      await load(id);
      return;
    }
    if (!data.tracks.length) {
      status(
        t(
          "No SRT or PGS tracks found. Place a matching .srt or .sup file next to the video.",
        ),
      );
      return;
    }
    status("");
    $("pick").hidden = false;
    $("track").replaceChildren(
      ...data.tracks.map((row) =>
        option(
          row.id,
          label({ ...row, title: "" }) +
            " · " +
            String(data.tracks.indexOf(row) + 1),
        ),
      ),
    );
    $("lang").value = "en";
    $("output").value = "da";
    picker();
  }
  function changes() {
    return [...$("cues").querySelectorAll("textarea")]
      .filter((el) => el.value !== el.dataset.original)
      .map((el) => ({ number: Number(el.dataset.number), value: el.value }));
  }
  async function update(id, approve = false) {
    const edits = changes();
    if (!edits.length && !approve) return true;
    const data = await api(root + "/" + job + "/review", {
      revision: draft.revision,
      edits,
      approve,
    });
    if (!current(id)) return false;
    draft.revision = data.revision;
    for (const el of $("cues").querySelectorAll("textarea"))
      el.dataset.original = el.value;
    return true;
  }
  $("track").onchange = $("lang").onchange = $("output").onchange = picker;
  $("name").onchange = () => {
    $("confirm").checked = false;
    check();
  };
  $("approve-check").onchange = $("confirm").onchange = check;
  $("pick").onsubmit = (e) => {
    e.preventDefault();
    if ($("begin").disabled) return;
    void action(async (id) => {
      const args = {
        ...choice,
        track: $("track").value,
        language: $("lang").value,
        output: $("output").value,
      };
      status(t("Finding subtitle tracks…"));
      const data = await api(root, args);
      if (!current(id)) return;
      job = data.id;
      $("pick").hidden = true;
      $("discard").hidden = false;
      await load(id);
    });
  };
  for (const [name, delta] of [
    ["prev", -1],
    ["next", 1],
  ])
    $(name).onclick = () =>
      action(async (id) => {
        if (await update(id)) await load(id, draft.page + delta);
      });
  $("keep").onclick = () =>
    action(async (id) => {
      if (!(await update(id))) return;
      status(t("Draft saved"));
      $("body").scrollTop = 0;
    });
  $("approve").onclick = () =>
    action(async (id) => {
      if ($("approve-check").checked && (await update(id, true)))
        await load(id);
    });
  $("download").onclick = () =>
    action(async (id) => {
      if (!(await update(id))) return;
      const link = element("a");
      link.href =
        "/api/" + root + "/" + job + "/download?revision=" + draft.revision;
      link.download = "subtitles." + draft.dest + ".srt";
      document.body.append(link);
      link.click();
      link.remove();
    });
  $("save").onclick = () =>
    action(async (id) => {
      if (!$("confirm").checked || !(await update(id))) return;
      await api(root + "/" + job + "/save", {
        revision: draft.revision,
        confirmed: true,
        alternate: $("name").value === "1",
      });
      if (current(id)) await load(id, draft.page);
    });
  $("reload").onclick = () => action((id) => load(id, draft?.page || 1));
  $("discard").onclick = () => {
    $("question").hidden = false;
    $("no").focus();
    clearTimeout(timer);
  };
  $("no").onclick = () => {
    $("question").hidden = true;
    if (!draft || ["reading", "translating"].includes(draft.phase))
      void action((id) => load(id));
  };
  $("yes").onclick = () =>
    action(async (id) => {
      await api(root + "/" + job, null, "DELETE");
      if (!current(id)) return;
      job = draft = undefined;
      $("cues").replaceChildren();
      $("review").hidden = $("discard").hidden = $("question").hidden = true;
      await open(id);
    });
  function close() {
    if (!busy && draft && changes().length && current(epoch)) {
      void action(async (id) => {
        if (await update(id)) dialog.close();
      });
    } else dialog.close();
  }
  dialog.oncancel = (e) => {
    e.preventDefault();
    close();
  };
  dialog.onclose = () => {
    reset();
    void history();
  };
  let historyVersion = 0;
  async function history() {
    const version = ++historyVersion,
      account = signedInScope;
    const visible = () =>
      appRole !== "viewer" &&
      !document.getElementById("conversion-library-panel").hidden &&
      !document.getElementById("conversions").hidden;
    $("history").replaceChildren();
    $("drafts").hidden = true;
    if (!visible()) return;
    try {
      const data = await api(root);
      if (version !== historyVersion || !visible() || account !== signedInScope)
        return;
      const names = {
        reading: "Reading subtitles",
        translating: "Translating on the server",
        review: "Preview",
        ocr: "Check recognized text",
        failed: "Check draft",
        saved: "Saved",
      };
      for (const entry of data.drafts) {
        const button = element(
          "button",
          entry.filename + " · " + t(names[entry.phase]),
          "secondary",
        );
        button.type = "button";
        button.onclick = () => {
          if (account !== signedInScope) return;
          reset();
          choice = { location: entry.location, item: entry.item };
          job = entry.id;
          user = account;
          $("film").textContent = entry.filename;
          dialog.showModal();
          void action((id) => load(id));
        };
        $("history").append(button);
      }
      $("drafts").hidden = !data.drafts.length;
    } catch {
      // A transient history failure must not block opening the video itself.
      if (version === historyVersion) $("drafts").hidden = true;
    }
  }
  for (const name of ["conversion-library-panel", "conversions", "workspace"])
    new MutationObserver(() => void history()).observe(
      document.getElementById(name),
      { attributes: true, attributeFilter: ["hidden"] },
    );
  $("close").onclick = close;
  new MutationObserver(() => {
    if (document.getElementById("workspace").hidden && dialog.open)
      dialog.close();
  }).observe(document.getElementById("workspace"), {
    attributes: true,
    attributeFilter: ["hidden"],
  });
  window.MediaSeedSubtitles = {
    open(location, row) {
      reset();
      choice = { location, item: row.id };
      user = signedInScope;
      $("film").textContent = row.name.split("/").pop();
      dialog.showModal();
      void action(open);
    },
  };
})();
