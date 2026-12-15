/* Pairing secrets live only in this page, until pairing, expiry or navigation. */
(() => {
  const panel = document.getElementById("conversion-library-panel");
  const page = document.getElementById("conversions");
  if (!panel || !page) return;
  const $ = (name) => document.getElementById("pc-" + name);
  const target = document.getElementById("cl-pc");
  const endpoint = "conversions/pcs";
  let scope,
    seq = 0,
    timer,
    expire,
    pairing,
    confirming,
    previous;
  const visible = () =>
    !panel.hidden && !page.hidden && appRole === "administrator";
  const phases = {
    offered: "Waiting for a free PC",
    download: "Transferring the original to the PC",
    encoding: "Converting on the PC",
    upload: "Receiving converted video",
    waiting: "Waiting for the PC",
    checking: "Checking video and preserving the original tracks on the server",
    server: "The server took this job before the PC started.",
    complete: "PC conversion verified on the server",
  };
  window.MediaSeedPCs = {
    describe(card, job) {
      const phase = job.pcPhase;
      if (!phases[phase] || ["error", "cancelled"].includes(job.status)) return;
      const text =
        job.pcOffline &&
        ["download", "encoding", "upload", "waiting"].includes(phase)
          ? t(
              "Connection lost. Start MediaSeed on the same PC to resume. The job stays reserved.",
            )
          : t(phases[phase]);
      card.append(element("p", text, "pc-phase muted"));
    },
  };
  function hide() {
    clearTimeout(expire);
    $("code").textContent = "";
    $("address").textContent = "";
    pairing = undefined;
    $("secret").hidden = true;
  }
  function status(row) {
    if (!row.paired) return t("Waiting for pairing");
    if (!row.online) return t("Offline");
    if (!row.ready) return t("Check the encoder on the PC");
    if (row.reserved) return t("Reserved");
    if (!row.idle) return t("PC in use");
    return t("Ready for a job");
  }
  function showDevices(devices) {
    if (pairing && !devices.some((row) => row.id === pairing && !row.paired))
      hide();
    const signature = JSON.stringify([
      locale(),
      devices.map(({ last, ...row }) => row),
    ]);
    if (signature === previous) return;
    previous = signature;
    const selected = target.value;
    const paired = devices.filter((row) => row.paired);
    const option = (value, text) =>
      Object.assign(element("option", text), { value });
    const options = [
      option("", t("Server")),
      ...paired.map((row) => option(row.id, row.name + " · " + status(row))),
    ];
    if (selected && !paired.some((row) => row.id === selected)) {
      options.push(
        Object.assign(option(selected, t("PC removed. Choose again.")), {
          disabled: true,
        }),
      );
    }
    target.replaceChildren(...options);
    target.value = selected;
    $("choose").hidden = !selected && !paired.length;
    if (target.selectedOptions[0]?.disabled)
      target.dispatchEvent(new Event("change"));
    $("list").replaceChildren(
      ...devices.map((row) => {
        const div = element("div", undefined, "pc-row");
        const summary = element("div");
        const detail = [status(row)];
        if (row.ready && row.online)
          detail.push(row.encoder === "nvidia" ? "NVIDIA" : "CPU");
        if (row.waiting) detail.push(t("{0} waiting", { 0: row.waiting }));
        if (row.reserved) detail.push(t("{0} reserved", { 0: row.reserved }));
        summary.append(
          element("strong", row.name),
          element("p", detail.join(" · "), "muted"),
        );
        const button = element("button", t("Remove access"), "secondary");
        button.type = "button";
        button.onclick = () => {
          confirming = row.id;
          $("target").textContent = row.name;
          $("revoke").showModal();
        };
        div.append(summary, button);
        return div;
      }),
    );
  }
  function reset() {
    seq++;
    clearTimeout(timer);
    hide();
    $("settings").hidden = true;
    $("settings").open = false;
    $("list").replaceChildren();
    $("status").textContent = "";
    $("name").value = "";
    $("choose").hidden = true;
    $("revoke").close();
    target.replaceChildren(
      Object.assign(element("option", t("Server")), { value: "" }),
    );
    target.dispatchEvent(new Event("change"));
    previous = scope = undefined;
  }
  async function load() {
    clearTimeout(timer);
    if (!visible()) {
      reset();
      return;
    }
    if (scope !== signedInScope) reset();
    scope = signedInScope;
    const attempt = ++seq;
    $("settings").hidden = false;
    try {
      const data = await api(endpoint);
      if (attempt !== seq || !visible() || scope !== signedInScope) return;
      showDevices(data.devices);
      $("status").textContent = data.devices.length
        ? ""
        : t("No PCs paired yet.");
    } catch (error) {
      if (attempt === seq && visible())
        $("status").textContent = t(error.message);
    } finally {
      if (attempt === seq && visible())
        timer = setTimeout(load, $("settings").open ? 4000 : 15000);
    }
  }
  $("pair").onsubmit = async (event) => {
    event.preventDefault();
    const name = $("name").value.trim();
    const button = $("pair").querySelector("button");
    if (!name || !visible() || button.disabled) return;
    const user = signedInScope;
    button.disabled = true;
    hide();
    clearTimeout(timer);
    seq++;
    try {
      const data = await api(endpoint, { name });
      if (!visible() || user !== signedInScope || !$("settings").open) return;
      pairing = data.id;
      $("address").textContent = location.origin;
      $("code").textContent = data.code;
      $("secret").hidden = false;
      $("name").value = "";
      expire = setTimeout(hide, 600000);
    } catch (error) {
      showNotification(t(error.message));
    } finally {
      button.disabled = false;
      void load();
    }
  };
  $("hide").onclick = hide;
  $("confirm").onclick = async () => {
    if (!visible() || !confirming || $("confirm").disabled) return;
    $("confirm").disabled = true;
    try {
      await api(endpoint + "/" + confirming, null, "DELETE");
      $("revoke").close();
      showNotification(t("PC access removed"), "success");
      window.dispatchEvent(new CustomEvent("conversion-refresh"));
    } catch (error) {
      $("revoke").close();
      showNotification(t(error.message));
    } finally {
      $("confirm").disabled = false;
      void load();
    }
  };
  $("settings").ontoggle = () => {
    if (!$("settings").open) hide();
    if (visible()) void load();
  };
  for (const node of [page, panel])
    new MutationObserver(load).observe(node, {
      attributes: true,
      attributeFilter: ["hidden"],
    });
  addEventListener("pagehide", reset);
  addEventListener("pageshow", () => {
    if (visible()) void load();
  });
  addEventListener("conversion-refresh", () => {
    if (visible()) void load();
  });
})();
