/* Shared by the two independent upload clients. No credentials or media go into the draft. */
(() => {
  const language = () =>
    document.querySelector('.hub-top[data-app="upload"]')?.lang ||
    document.documentElement.lang;
  const say = (da, en) => (language() === "en" ? en : da);
  const make = (tag, value, cls) => {
    const element = document.createElement(tag);
    if (value != null) element.textContent = value;
    if (cls) element.className = cls;
    return element;
  };
  const button = (title, action, cls) => {
    const el = make("button", title, cls);
    el.type = "button";
    el.onclick = action;
    return el;
  };
  function size(bytes) {
    const scale = bytes >= 2 ** 30 ? 30 : bytes >= 2 ** 20 ? 20 : 10;
    return (
      (bytes / 2 ** scale).toLocaleString(
        language() === "en" ? "en-GB" : "da-DK",
        { maximumFractionDigits: 2 },
      ) +
      " " +
      { 30: "GiB", 20: "MiB", 10: "KiB" }[scale]
    );
  }
  function review(root, plan) {
    const dialog = make("dialog", null, "prep-check");
    const title = make(
      "h2",
      plan.resume
        ? say("Genoptag klargøring", "Resume preparation")
        : say("Kontrollér upload", "Review upload"),
    );
    title.id = "prep-review-title";
    title.tabIndex = -1;
    dialog.setAttribute("aria-labelledby", title.id);
    const top = make("header");
    top.append(
      title,
      make(
        "span",
        say("Adgang kontrolleret", "Access verified"),
        "prep-access",
      ),
    );
    const body = make("div", null, "prep-review-body");
    if (plan.resume)
      body.append(
        make(
          "p",
          say(
            "En ny opgave bruger de gemte valg og læser filerne forfra. Den afbrudte kopi bevares.",
            "A new job will use your saved choices and read the files again. The interrupted copy is preserved.",
          ),
        ),
      );
    if (plan.redirected)
      body.append(
        make(
          "p",
          say(
            "Det tidligere mål findes allerede. Kontrollér den nye mappe nedenfor.",
            "The previous target already exists. Review the new folder below.",
          ),
          "prep-attention",
        ),
      );
    for (const [index, item] of plan.items.entries()) {
      const row = make("section", null, "prep-item");
      if (plan.items.length > 1)
        row.append(
          make(
            "h3",
            say("Upload ", "Upload ") + (index + 1) + " / " + plan.items.length,
          ),
        );
      const info = make("dl");
      const field = (label, value) =>
        info.append(make("dt", label), make("dd", value));
      field(say("Kilde", "Source"), item.source);
      field(
        say("Mål", "Target"),
        [
          item.workspace ? say("Appens arbejdsmappe", "App workspace") : "",
          item.destination,
        ]
          .filter(Boolean)
          .join(" / "),
      );
      field(
        item.count > 1
          ? say("Første fil", "First file")
          : say("Filnavn", "Filename"),
        item.filename,
      );
      if (item.count > 1)
        field(say("Antal videoer", "Video count"), item.count);
      field(
        say("Bilag", "Attachments"),
        [
          "NFO",
          "MediaInfo",
          say("Beskrivelse", "Description"),
          item.screenshots ? item.screenshots + " PNG" : null,
          item.localTorrent
            ? "Torrent"
            : say("Torrent laves på trackeren", "Torrent created on tracker"),
        ]
          .filter(Boolean)
          .join(" · "),
      );
      row.append(info);
      body.append(row);
    }
    const first = plan.items[0];
    const preservation =
      first.mode === "in_place"
        ? say(
            "Den konverterede kopi kan få nyt navn i samme mappe. Den oprindelige kildefilm bevares.",
            "The converted copy can be renamed in its folder. The source movie is kept.",
          )
        : first.mode === "source"
          ? say(
              "Den valgte video bruges direkte uden at blive kopieret eller omdøbt.",
              "The selected video is used directly without copying or renaming.",
            )
          : say(
              "Der oprettes en separat kopi. Originale filer og navne bevares.",
              "A separate copy is created. Original files and names are preserved.",
            );
    body.append(make("p", preservation, "prep-note"));
    if (first.nfoInPayload)
      body.append(
        make(
          "p",
          say(
            "Den genererede NFO følger også med videoen.",
            "The generated NFO also accompanies the video.",
          ),
          "prep-note",
        ),
      );
    const capacity = make("div", null, "prep-space");
    const amounts = [
      [say("Kilde", "Source"), plan.sourceBytes],
      [say("Behov inkl. margen", "Required incl. margin"), plan.requiredBytes],
      [
        plan.requiredBytes
          ? say("Ledig på mål", "Free on target")
          : say("Ledig til bilag", "Free for attachments"),
        plan.freeBytes,
      ],
    ];
    for (const [label, bytes] of amounts) {
      const metric = make("span", label);
      metric.append(
        make("strong", bytes ? size(bytes) : say("Ingen kopi", "No copy")),
      );
      capacity.append(metric);
    }
    body.append(
      capacity,
      make(
        "p",
        say(
          "Kun lokal klargøring. Intet sendes til en tracker.",
          "Local preparation only. Nothing is posted to a tracker.",
        ),
        "prep-note",
      ),
    );
    const actions = make("div", null, "prep-actions");
    const back = button(say("Tilbage", "Back"), () => dialog.close("cancel"));
    const ok = button(
      plan.resume
        ? say("Genoptag", "Resume")
        : say("Start klargøring", "Start preparation"),
      () => dialog.close("start"),
      "primary",
    );
    ok.dataset.prepConfirm = "true";
    actions.append(back, ok);
    dialog.append(top, body, actions);
    root.append(dialog);
    return new Promise((resolve) => {
      dialog.addEventListener(
        "close",
        () => {
          dialog.remove();
          resolve(dialog.returnValue === "start");
        },
        { once: true },
      );
      dialog.showModal();
      title.focus({ preventScroll: true });
    });
  }
  function explain(form, embedded, version) {
    const box = make("details", null, "prep-about");
    box.append(
      make(
        "summary",
        embedded
          ? say("Upload i MediaSeed", "Upload in MediaSeed")
          : say("Selvstændig MediaUpload", "Standalone MediaUpload"),
      ),
    );
    box.append(
      make(
        "p",
        embedded
          ? say(
              "Du bruger MediaSeeds egne job og login. Du behøver ikke installere MediaUpload.",
              "You are using MediaSeed jobs and sign-in. No MediaUpload installation is needed.",
            )
          : say(
              "Denne app har egen kø, kladder og login. MediaSeeds uploadvisning har sine egne job.",
              "This app has its own queue, drafts and login. The upload view in MediaSeed has separate jobs.",
            ),
      ),
    );
    if (version)
      box.append(
        make("small", (embedded ? "MediaSeed " : "MediaUpload ") + version),
      );
    form.before(box);
    return box;
  }
  function annotate(row, job, resume) {
    if (job.missingAttachments?.length) {
      row.append(
        make(
          "p",
          say("Manglende bilag · ", "Missing attachments · ") +
            job.missingAttachments.join(" · "),
          "prep-attention",
        ),
      );
    }
    if (job.canResume && job.state === "interrupted") {
      const retry = button(
        say("Gennemgå og genoptag", "Review and resume"),
        async () => {
          retry.disabled = true;
          try {
            await resume(job.id);
          } finally {
            retry.disabled = false;
          }
        },
        "primary",
      );
      retry.dataset.prepResume = "true";
      row.append(retry);
    }
  }

  // Session-scoped encryption lets a hard reload restore selections after sign-in.
  // Never save passkeys, passwords, raw form contents or announce URLs.
  async function enableDraft(
    identity,
    read,
    restore,
    form,
    about,
    skipRestore,
  ) {
    if (!identity.viewKey || !crypto.subtle) return null;
    const name = "mh.preparation.v1";
    const key = await crypto.subtle.importKey(
      "raw",
      Uint8Array.from(atob(identity.viewKey), (x) => x.charCodeAt(0)),
      "AES-GCM",
      false,
      ["encrypt", "decrypt"],
    );
    let seq = 0,
      dirty = false;
    const discard = () => {
      seq++;
      dirty = false;
      try {
        sessionStorage.removeItem(name);
      } catch {}
    };
    const save = async () => {
      if (!dirty) return;
      const ticket = ++seq;
      try {
        const draft = read();
        if (draft === false) return discard();
        if (!draft) return;
        const iv = crypto.getRandomValues(new Uint8Array(12));
        const values = new TextEncoder().encode(
          JSON.stringify({ time: Date.now(), draft }),
        );
        const encrypted = new Uint8Array(
          await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, values),
        );
        let text = "";
        for (let i = 0; i < encrypted.length; i += 8192)
          text += String.fromCharCode(...encrypted.subarray(i, i + 8192));
        if (ticket === seq)
          sessionStorage.setItem(
            name,
            JSON.stringify({ iv: [...iv], cipher: btoa(text) }),
          );
      } catch {
        if (!about.querySelector(".prep-attention"))
          about.append(
            make(
              "p",
              say(
                "Kladden kan ikke gemmes i denne fane.",
                "The draft could not be saved in this tab.",
              ),
              "prep-attention",
            ),
          );
      }
    };
    let saved;
    try {
      const payload = JSON.parse(sessionStorage.getItem(name) || "null");
      if (payload) {
        const { iv, cipher } = payload;
        const text = await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: Uint8Array.from(iv) },
          key,
          Uint8Array.from(atob(cipher), (x) => x.charCodeAt(0)),
        );
        const result = JSON.parse(new TextDecoder().decode(text));
        if (Date.now() - result.time < 86400000) saved = result.draft;
        else discard();
      }
    } catch {
      discard();
    }
    if (saved && !skipRestore) {
      try {
        await restore(saved);
        dirty = true;
        const status = make(
          "p",
          say(
            "Kladden er gendannet. Kontrollér valgene før start.",
            "Draft restored. Check the selections before starting.",
          ),
          "prep-restored",
        );
        status.setAttribute("role", "status");
        status.append(
          button(
            say("Glem kladde", "Forget draft"),
            () => {
              discard();
              status.remove();
            },
            "prep-discard",
          ),
        );
        form.before(status);
        form.addEventListener("reset", () => status.remove(), { once: true });
        form.addEventListener("prep-sent", () => status.remove(), {
          once: true,
        });
      } catch {
        discard();
        form.before(
          make(
            "p",
            say(
              "En gemt fil eller mappe kunne ikke åbnes. Vælg den igen.",
              "A saved file or directory could not be opened. Select it again.",
            ),
            "prep-attention",
          ),
        );
      }
    }
    const changed = () => {
      dirty = true;
      queueMicrotask(save);
    };
    for (const event of ["input", "change"])
      form.addEventListener(event, changed);
    form.addEventListener("click", (event) => {
      if (event.target.closest("button[type=button]")) changed();
    });
    form.addEventListener("reset", discard);
    window.addEventListener("pagehide", save);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) void save();
    });
    return {
      discard: () => {
        discard();
        form.dispatchEvent(new Event("prep-sent"));
      },
      save,
      changed,
    };
  }
  globalThis.MediaPreparation = { review, explain, annotate, enableDraft };
})();
