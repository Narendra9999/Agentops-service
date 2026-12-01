const $ = (s) => document.querySelector(s);
let catalog,
  draft = null,
  version = 0,
  step = 0;
const datasets = {};
function message(text, error = false) {
  $("#notice").textContent = text;
  $("#notice").style.color = error ? "#a73530" : "#267775";
}
async function api(url, options = {}) {
  const r = await fetch(url, options);
  if (!r.ok) {
    let p = await r.json();
    throw Error(
      typeof p.detail === "string" ? p.detail : JSON.stringify(p.detail),
    );
  }
  return r.json();
}
const titles = [
  ["Connect your agent", "Bring your implementation. Keep your orchestration."],
  [
    "Protect every interaction",
    "Configure the policies around your agent’s public interface.",
  ],
  [
    "Define what good looks like",
    "Set quality criteria and representative test cases.",
  ],
  [
    "Review & export",
    "Validate the integration before preparing your team package.",
  ],
];
function go(n) {
  step = Math.max(0, Math.min(3, n));
  document
    .querySelectorAll("[data-panel]")
    .forEach((p) => (p.hidden = +p.dataset.panel !== step));
  document.querySelectorAll("[data-step]").forEach((p) => {
    p.classList.toggle("current", +p.dataset.step === step);
    p.classList.toggle("done", +p.dataset.step < step);
    p.querySelector("i").textContent =
      +p.dataset.step < step ? "✓" : +p.dataset.step + 1;
    if (+p.dataset.step === step) p.setAttribute("aria-current", "step");
    else p.removeAttribute("aria-current");
  });
  document
    .querySelectorAll("[data-nav]")
    .forEach((p) => p.classList.toggle("active", +p.dataset.nav === step));
  $("#page-title").textContent = titles[step][0];
  $("#page-subtitle").textContent = titles[step][1];
  $("#back").disabled = step === 0;
  $("#next").hidden = step === 3;
  refreshSummary();
}
$("#steps").onclick = (e) => {
  const item = e.target.closest("[data-step]");
  if (item) go(+item.dataset.step);
};
$("#nav").onclick = (e) => {
  const item = e.target.closest("[data-nav]");
  if (item) go(+item.dataset.nav);
};
$("#back").onclick = () => go(step - 1);
$("#next").onclick = () => go(step + 1);
function refreshSummary() {
  const policies = [...$("#policies").children].map((c) => c.read());
  const scorers = [...$("#scorers").children].map((c) => c.read());
  let t = null;
  try {
    t = JSON.parse($("#target").value);
  } catch (_) {
    /* no package selected */
  }
  $("#summary-agent").textContent = $("#name").value.trim() || "Not named";
  $("#breadcrumb").textContent = $("#name").value.trim() || "New agent";
  $("#summary-target").textContent = t
    ? t.module + "." + t.class
    : "Not selected";
  $("#module").value = t?.module || "";
  $("#summary-protocol").textContent =
    $("#protocol").selectedOptions[0].textContent;
  const enabled = policies.filter((p) => p.enabled !== false);
  $("#summary-policies").textContent = enabled.length + " enabled policies";
  const cases = Object.values(datasets).reduce(
    (n, rows) => n + (Array.isArray(rows) ? rows.length : 0),
    0,
  );
  $("#summary-evaluation").textContent =
    scorers.length + " custom scorers · " + cases + " test cases";
  $("#policy-empty").hidden = policies.length > 0;
  $("#scorer-empty").hidden = scorers.length > 0;
  const output = enabled.filter((p) => p.phases.includes("output"));
  const compatible =
    output.length > 0 &&
    output.every(
      (p) =>
        p.response_evaluation === "streaming" &&
        (p.type === "pii" ? p.action === "mask" : p.action === "block"),
    );
  $("#release-badge").textContent =
    output.length === 0
      ? "No output checks"
      : compatible
        ? "Progressive streaming"
        : "Full response";
  $("#release-badge").className = compatible ? "badge" : "badge gray";
  const modes = new Set(output.map((p) => p.response_evaluation));
  $("#release").value =
    modes.size > 1 ? "mixed" : output[0]?.response_evaluation || "full";
  $("#release-note").textContent = compatible
    ? "Compatible output checks run on adjacent text blocks before release. PII masking retains a safety tail."
    : output.length
      ? "The complete answer is checked before release. One or more selected policies require buffering."
      : "Add an output policy to evaluate response content. No output guardrails are currently selected.";
  $("#review-summary").textContent =
    (t ? "Target: " + t.module + "." + t.class : "Target not selected") +
    " · " +
    enabled.length +
    " guardrails · " +
    scorers.length +
    " custom scorers · " +
    cases +
    " test cases";
}
function dirty() {
  $("#download").hidden = true;
  $("#validation-state").textContent = "Not validated";
  $("#validation-state").className = "badge gray";
  $("#revision-badge").textContent = version
    ? "Unsaved changes · revision " + version
    : "Unsaved draft";
  $("#summary-revision").textContent = $("#revision-badge").textContent;
  refreshSummary();
}
function compactEditor(card, kind, initial, sync = () => {}) {
  let enabled = initial.enabled !== false;
  const read = card.read;
  card.read = () => ({ ...read(), enabled });
  card.className = "policy-card";
  const body = document.createElement("div");
  body.className = "body";
  while (card.firstChild) body.append(card.firstChild);
  const dialog = document.createElement("dialog");
  dialog.className = "modal";
  dialog.setAttribute(
    "aria-label",
    kind === "policy" ? "Configure guardrail" : "Configure custom scorer",
  );
  const header = document.createElement("div");
  header.className = "ph";
  const title = document.createElement("h2");
  title.textContent =
    kind === "policy" ? "Configure guardrail" : "Custom rubric scorer";
  header.append(title);
  const close = document.createElement("button");
  close.className = "btn small";
  close.textContent = "Close";
  header.append(close);
  const row = document.createElement("div");
  row.className = "policy";
  const footer = document.createElement("div");
  footer.className = "editor-footer";
  const cancel = document.createElement("button");
  cancel.className = "btn";
  cancel.textContent = "Cancel";
  const save = document.createElement("button");
  save.className = "btn primary";
  save.textContent = kind === "policy" ? "Save policy" : "Save scorer";
  footer.append(cancel, save);
  body.append(footer);
  dialog.append(header, body);
  card.append(row, dialog);
  const remove = [...body.querySelectorAll("button")].find((b) =>
    b.textContent.startsWith("Remove"),
  );
  remove.className = "btn small";
  remove.onclick = () => {
    dialog.close();
    card.remove();
    dirty();
  };
  let snapshot = [],
    isNew = Object.keys(initial).length === 0;
  function snapshotFields() {
    snapshot = [...body.querySelectorAll("input,select,textarea")].map((e) => [
      e,
      e.value,
      e.checked,
    ]);
  }
  function cancelEdit() {
    for (const [e, value, checked] of snapshot) {
      e.value = value;
      e.checked = checked;
    }
    sync();
    dialog.close();
    if (isNew) card.remove();
    refreshSummary();
  }
  function open() {
    snapshotFields();
    dialog.showModal();
  }
  function draw() {
    row.replaceChildren();
    const data = card.read();
    if (kind === "policy") {
      const rank = document.createElement("span");
      rank.className = "num";
      rank.textContent = data.rank;
      row.append(rank);
    }
    const icon = document.createElement("div");
    const policyColors = {pii: "", custom: "orange", jailbreak: "policy-purple", hallucination: "policy-teal", unsafe: "policy-red"};
    icon.className = "icon " + (kind === "scorer" ? "blue" : policyColors[data.type] || "");
    const policyIcons = {
      jailbreak: {label: "Jailbreak detection", paths: ["M7 11V7a5 5 0 0 1 9-3", "M5 11h14v10H5z", "M12 15v2"]},
      hallucination: {label: "Hallucination detection", paths: ["M6 15a4 4 0 0 1-1-7 4 4 0 0 1 7-4 4 4 0 0 1 7 2 4 4 0 0 1 0 8 4 4 0 0 1-6 2 4 4 0 0 1-7-1Z", "M8 19a1 1 0 1 0 0 .01Z", "M4 22h.01"]},
      unsafe: {label: "Unsafe content", paths: ["m12 3 10 18H2z", "M12 9v5", "M12 17h.01"]},
    };
    const specification = kind === "policy" && policyIcons[data.type];
    if (specification) {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      for (const [key, value] of Object.entries({viewBox: "0 0 24 24", width: "21", height: "21", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round"})) svg.setAttribute(key, value);
      for (const d of specification.paths) {
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", d);
        svg.append(path);
      }
      icon.setAttribute("role", "img");
      icon.setAttribute("aria-label", specification.label);
      icon.append(svg);
    } else {
      icon.textContent = kind === "scorer" ? "◎" : data.type === "pii" ? "◈" : "✦";
      icon.setAttribute("aria-hidden", "true");
    }
    row.append(icon);
    const info = document.createElement("div");
    info.className = "policyinfo";
    const name = document.createElement("strong");
    name.textContent =
      data.name || (kind === "policy" ? "New guardrail" : "New scorer");
    if (data.type === "custom") {
      const custom = document.createElement("span");
      custom.className = "pill";
      custom.textContent = "Custom";
      name.append(" ", custom);
    }
    const detail = document.createElement("p");
    detail.textContent =
      kind === "scorer"
        ? "Custom rubric · Weight " + data.weight
        : (data.type === "pii"
            ? data.classifications.length + " classifications"
            : data.type === "custom"
              ? "Custom prompt"
              : "LLM judge") +
          " · " +
          data.action[0].toUpperCase() +
          data.action.slice(1);
    info.append(name, detail);
    row.append(info);
    const phase = document.createElement("span");
    phase.className = kind === "scorer" ? "badge blue" : "pill";
    phase.textContent =
      kind === "scorer"
        ? "Threshold ≥ " + data.threshold
        : data.phases.length === 2
          ? "Input + output"
          : data.phases[0] === "input"
            ? "Input"
            : "Output";
    row.append(phase);
    if (kind === "policy") {
      const toggle = document.createElement("button");
      toggle.className = "toggle" + (enabled ? "" : " off");
      toggle.setAttribute("role", "switch");
      toggle.setAttribute("aria-checked", String(enabled));
      toggle.setAttribute("aria-label", "Enable " + (data.name || "guardrail"));
      toggle.onclick = () => {
        enabled = !enabled;
        draw();
        dirty();
      };
      row.append(toggle);
    }
    const edit = document.createElement("button");
    edit.className = "btn small";
    edit.textContent = "Edit";
    edit.setAttribute("aria-label", "Edit " + data.name);
    edit.onclick = open;
    row.append(edit);
    row.classList.toggle("disabled", !enabled);
  }
  close.onclick = cancelEdit;
  cancel.onclick = cancelEdit;
  dialog.addEventListener("cancel", (e) => {
    e.preventDefault();
    cancelEdit();
  });
  save.onclick = () => {
    isNew = false;
    draw();
    dialog.close();
    dirty();
  };
  draw();
  card.draw = draw;
  // showModal requires the dialog to be attached to the document first.
  if (isNew) requestAnimationFrame(open);
}
function field(parent, label, type, value) {
  const l = document.createElement("label");
  l.textContent = label;
  const i = document.createElement(
    type === "textarea" ? "textarea" : type === "select" ? "select" : "input",
  );
  i.setAttribute("aria-label", label);
  if (type !== "textarea" && type !== "select") i.type = type;
  i.value = value ?? "";
  l.append(i);
  parent.append(l);
  return i;
}
function select(parent, label, values, value) {
  const s = field(parent, label, "select", "");
  for (const v of values) {
    const o = document.createElement("option");
    o.value = v;
    o.textContent = v;
    s.append(o);
  }
  s.value = value || values[0];
  return s;
}
function policy(initial = {}) {
  const card = document.createElement("div");
  card.className = "card";
  const grid = document.createElement("div");
  grid.className = "two";
  card.append(grid);
  const name = field(grid, "Policy name", "text", initial.name || "");
  const type = select(
    grid,
    "Guardrail type",
    catalog.guardrails,
    initial.type || "pii",
  );
  const rank = field(grid, "Rank", "number", initial.rank ?? 1);
  const phase = select(
    grid,
    "Phase",
    ["input", "output", "both"],
    initial.phases?.length === 1 ? initial.phases[0] : "both",
  );
  const action = select(
    grid,
    "Action",
    ["mask", "block", "redact"],
    initial.action || "mask",
  );
  const evaluation = select(
    grid,
    "Response evaluation",
    ["full", "streaming"],
    initial.response_evaluation || "full",
  );
  const windowSize = field(
    grid,
    "Recent input turns",
    "number",
    initial.conversation_window || 1,
  );
  const model = field(card, "Judge endpoint", "text", initial.model || "");
  const prompt = field(card, "Judge prompt", "textarea", initial.prompt || "");
  const classes = document.createElement("div");
  classes.className = "classifications";
  const checks = [];
  for (const value of catalog.classifications) {
    const l = document.createElement("label");
    l.className = "check";
    const c = document.createElement("input");
    c.type = "checkbox";
    c.checked =
      !initial.classifications || initial.classifications.includes(value);
    l.append(c, document.createTextNode(value));
    classes.append(l);
    checks.push([value, c]);
  }
  card.append(classes);
  const remove = document.createElement("button");
  remove.textContent = "Remove policy";
  remove.onclick = () => card.remove();
  card.append(remove);
  function sync() {
    const pii = type.value === "pii";
    model.parentElement.hidden = pii;
    prompt.parentElement.hidden = pii;
    classes.hidden = !pii;
    [...action.options].forEach(
      (o) =>
        (o.disabled = pii
          ? !["mask", "block"].includes(o.value)
          : o.value === "mask"),
    );
    if (action.selectedOptions[0].disabled)
      action.value = pii ? "mask" : "block";
  }
  type.onchange = () => {
    prompt.value = catalog.prompts[type.value] || "";
    sync();
  };
  sync();
  card.read = () => ({
    name: name.value.trim(),
    type: type.value,
    rank: +rank.value,
    phases: phase.value === "both" ? ["input", "output"] : [phase.value],
    action: action.value,
    response_evaluation: evaluation.value,
    conversation_window: +windowSize.value,
    ...(type.value === "pii"
      ? { classifications: checks.filter(([, c]) => c.checked).map(([v]) => v) }
      : {
          model: model.value.trim(),
          prompt: prompt.value || catalog.prompts[type.value] || "",
        }),
  });
  $("#policies").append(card);
  compactEditor(card, "policy", initial, sync);
  card.setEvaluation = (value) => {
    evaluation.value = value;
    card.draw();
  };
  refreshSummary();
}
function scorer(initial = {}) {
  const card = document.createElement("div");
  card.className = "card";
  const name = field(
    card,
    "Scorer name",
    "text",
    initial.name || "answer_quality",
  );
  const criteria = field(
    card,
    "Criteria",
    "textarea",
    initial.criteria ||
      "Assess whether the response answers the request using supplied evidence.",
  );
  const rubric = field(
    card,
    "Numbered rubric",
    "textarea",
    initial.rubric ||
      "- 1: Incorrect or unsupported answer.\n- 2: Major omissions.\n- 3: Partly correct.\n- 4: Correct with minor omissions.\n- 5: Complete and supported.",
  );
  const grid = document.createElement("div");
  grid.className = "two";
  card.append(grid);
  const weight = field(grid, "Weight", "number", initial.weight ?? 1);
  const threshold = field(
    grid,
    "Passing threshold",
    "number",
    initial.threshold ?? 4,
  );
  const remove = document.createElement("button");
  remove.textContent = "Remove scorer";
  remove.onclick = () => card.remove();
  card.append(remove);
  card.read = () => ({
    name: name.value.trim(),
    type: "rubric",
    enabled: true,
    criteria: criteria.value,
    rubric: rubric.value,
    weight: +weight.value,
    threshold: +threshold.value,
  });
  $("#scorers").append(card);
  compactEditor(card, "scorer", initial);
  refreshSummary();
}
function targets(list) {
  $("#target").replaceChildren();
  for (const t of list) {
    const o = document.createElement("option");
    o.value = JSON.stringify(t);
    o.textContent = t.module + " · " + t.class;
    $("#target").append(o);
  }
}
function definition() {
  if (!draft) throw Error("Upload an agent ZIP first");
  const t = JSON.parse($("#target").value);
  return {
    name: $("#name").value.trim(),
    inference: {
      target_module: t.module,
      target_class: t.class,
      target_protocol: $("#protocol").value,
    },
    guardrails: {
      enabled: $("#policies").children.length > 0,
      stream_chunk_chars: +$("#chunk").value,
      policies: [...$("#policies").children].map((c) => c.read()),
    },
    scorers: [...$("#scorers").children].map((c) => c.read()),
    evaluation_judge: $("#eval-judge").value.trim(),
    datasets,
  };
}
function status() {
  $("#draft-status").textContent = draft
    ? `Draft ${draft} · revision ${version}`
    : "No package uploaded";
  $("#download").hidden = true;
  $("#revision-badge").textContent = version
    ? "Saved revision " + version
    : "Unsaved draft";
  $("#summary-revision").textContent = $("#revision-badge").textContent;
  refreshSummary();
}
async function perform(f) {
  try {
    message("Working…");
    await f();
  } catch (e) {
    message(e.message, true);
  }
}
$("#zip").onchange = () =>
  perform(async () => {
    const file = $("#zip").files[0];
    if (!file) return;
    if (file.size > catalog.upload_limit) throw Error("ZIP exceeds 10 MiB");
    const r = await api("/api/drafts", {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: file,
    });
    draft = r.id;
    version = 0;
    targets(r.targets);
    dirty();
    $("#filename").textContent = file.name;
    $("#package-state").textContent = "Inspected";
    $("#filetree").textContent = r.files.join("\n");
    status();
    $("#upload-info").textContent =
      `Inspected ${r.files.length} files · ${r.targets.length} target classes found`;
    message("Package inspected. Select your public target class.");
  });
$("#add-policy").onclick = () =>
  catalog ? policy() : message("Wait for the policy catalog to load.", true);
$("#add-scorer").onclick = () => scorer();
for (const kind of ["golden", "adversarial"])
  $("#" + kind).onchange = () =>
    perform(async () => {
      const f = $("#" + kind).files[0];
      if (f.size > 1000000) throw Error("Dataset must be under 1 MB");
      datasets[kind] = JSON.parse(await f.text());
      $("#" + kind + "-state").textContent =
        f.name +
        " · " +
        (Array.isArray(datasets[kind]) ? datasets[kind].length : "?") +
        " test cases";
      dirty();
      message("Dataset loaded; schema will be checked on validation.");
    });
$("#validate").onclick = () =>
  perform(async () => {
    const r = await api(`/api/drafts/${draft}/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ definition: definition() }),
    });
    $("#report").textContent = JSON.stringify(r, null, 2);
    $("#validation-state").textContent = "Validation passed";
    $("#validation-state").className = "badge";
    $("#report-details").open = true;
    message(
      "Structural validation passed. Agent execution and endpoint permissions are not tested.",
    );
  });
$("#save").onclick = () =>
  perform(async () => {
    const r = await api(`/api/drafts/${draft}/revisions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        definition: definition(),
        expected_version: version,
      }),
    });
    version = r.version;
    status();
    $("#download").href = `/api/drafts/${draft}/package`;
    $("#download").hidden = false;
    $("#validation-state").textContent = "Saved & validated";
    $("#validation-state").className = "badge";
    message("Validated revision saved. Your package is ready.");
  });
$("#resume").onclick = () =>
  perform(async () => {
    const r = await api(
      "/api/drafts/" + encodeURIComponent($("#resume-id").value.trim()),
    );
    draft = r.id;
    version = r.version;
    targets(r.targets);
    if (r.definition) {
      const d = r.definition;
      $("#name").value = d.name;
      $("#protocol").value = d.inference.target_protocol;
      $("#target").value = JSON.stringify({
        module: d.inference.target_module,
        class: d.inference.target_class,
      });
      $("#policies").replaceChildren();
      d.guardrails.policies.forEach(policy);
      $("#chunk").value = d.guardrails.stream_chunk_chars;
      $("#scorers").replaceChildren();
      d.scorers.forEach(scorer);
      $("#eval-judge").value = d.evaluation_judge;
      for (const k of Object.keys(datasets)) delete datasets[k];
      Object.assign(datasets, d.datasets);
    }
    status();
    $("#package-state").textContent = "Saved package";
    for (const kind of ["golden", "adversarial"])
      $("#" + kind + "-state").textContent = datasets[kind]
        ? datasets[kind].length + " saved test cases"
        : "No dataset selected";
    message("Draft restored.");
  });
api("/api/catalog")
  .then((c) => {
    catalog = c;
    $("#storage").textContent = c.storage;
    go(0);
  })
  .catch((e) => message(e.message, true));

for (const id of ["name", "target", "protocol", "chunk", "eval-judge"]) {
  $("#" + id).addEventListener("input", dirty);
  $("#" + id).addEventListener("change", dirty);
}
$("#release").onchange = () => {
  const mode = $("#release").value;
  for (const card of $("#policies").children)
    if (card.read().phases.includes("output")) card.setEvaluation(mode);
  dirty();
};
