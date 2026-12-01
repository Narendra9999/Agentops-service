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
function go(n) {
  step = Math.max(0, Math.min(3, n));
  document
    .querySelectorAll("[data-panel]")
    .forEach((p) => (p.hidden = +p.dataset.panel !== step));
  document
    .querySelectorAll("[data-step]")
    .forEach((p) => p.classList.toggle("active", +p.dataset.step === step));
  $("#back").disabled = step === 0;
  $("#next").hidden = step === 3;
}
$("#steps").onclick = (e) => {
  if (e.target.dataset.step) go(+e.target.dataset.step);
};
$("#back").onclick = () => go(step - 1);
$("#next").onclick = () => go(step + 1);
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
  grid.className = "grid";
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
  grid.className = "grid";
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
    status();
    $("#upload-info").textContent =
      `Inspected ${r.files.length} files · ${r.targets.length} target classes found`;
    message("Package inspected. Select your public target class.");
  });
$("#add-policy").onclick = () => policy();
$("#add-scorer").onclick = () => scorer();
for (const kind of ["golden", "adversarial"])
  $("#" + kind).onchange = () =>
    perform(async () => {
      const f = $("#" + kind).files[0];
      if (f.size > 1000000) throw Error("Dataset must be under 1 MB");
      datasets[kind] = JSON.parse(await f.text());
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
    message("Draft restored.");
  });
api("/api/catalog")
  .then((c) => {
    catalog = c;
    $("#storage").textContent = c.storage;
    go(0);
  })
  .catch((e) => message(e.message, true));
