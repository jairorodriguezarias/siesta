const phaseRole = {
  interview: "planner", intent_review: "consultant",
  specification: "planner", planning: "planner",
  design_review: "consultant", design_repair: "planner",
  implementation: "worker", issue_review: "consultant",
  review: "consultant", verification: "worker", completion: "worker",
  learning: "consultant", iteration_specification: "planner",
  iteration_planning: "planner",
};
const primaryPhases = new Set([
  "interview", "specification", "planning", "design_review", "design_repair", "implementation",
  "review", "verification",
]);
const validationLabels = {
  compatible: "text and write checked",
  text_only: "text only checked",
  incompatible: "check failed",
  stale: "recheck needed",
  invalid: "invalid check evidence",
  unchecked: "not checked",
};

function option(value, label, disabled = false) {
  const node = document.createElement("option");
  node.value = value;
  node.textContent = label;
  node.disabled = disabled;
  return node;
}

function modelSelect(catalog, inherited, selected = "") {
  const select = document.createElement("select");
  select.className = "model-route";
  select.append(option("", `Inherited · ${inherited?.model || "configured role"}`));
  let found = !selected;
  for (const model of catalog.models || []) {
    const label = `${model.origin === "cloud" ? "Cloud" : model.origin === "local" ? "Local" : "Unknown"} · ${model.id}`;
    const ready = model.pi_registered && (model.available ?? model.installed) && !model.preparation;
    const status = ready
      ? validationLabels[model.validation?.status] || validationLabels.unchecked
      : "setup needed";
    select.append(option(model.id, `${label} · ${status}`, !ready && model.id !== selected));
    if (model.id === selected) found = true;
  }
  if (!found) select.append(option(selected, `Saved · ${selected} · unavailable`));
  select.value = selected;
  select.setAttribute("aria-label", "Model route");
  return select;
}

function phaseRow(phase, catalog, selection) {
  const row = document.createElement("label");
  row.className = "model-route-row";
  const name = document.createElement("span");
  name.textContent = phase === "review" ? "code review" : phase.replaceAll("_", " ");
  const role = phaseRole[phase] || "consultant";
  const select = modelSelect(catalog, selection.role_defaults?.[role],
                             selection.phases?.[phase]?.model || "");
  select.setAttribute("aria-label", name.textContent + " model");
  select.dataset.phase = phase;
  row.append(name, select);
  return row;
}

function agentRow(catalog, phase = "", agent = "", model = "") {
  const row = document.createElement("div");
  row.className = "model-route-row agent-route-row";
  const phaseSelect = document.createElement("select");
  phaseSelect.setAttribute("aria-label", "Agent phase");
  for (const value of catalog.phases || []) phaseSelect.append(option(value, value.replaceAll("_", " ")));
  phaseSelect.value = phase || catalog.phases?.[0] || "";
  phaseSelect.className = "agent-phase";
  const agentSelect = document.createElement("select");
  agentSelect.setAttribute("aria-label", "Agent identity");
  for (const value of catalog.agents || []) agentSelect.append(option(value, value));
  agentSelect.value = agent || catalog.agents?.[0] || "";
  agentSelect.className = "agent-id";
  const modelChoice = modelSelect(catalog, null, model);
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "Remove";
  remove.setAttribute("aria-label", "Remove agent route");
  remove.addEventListener("click", () => row.remove());
  row.append(phaseSelect, agentSelect, modelChoice, remove);
  return row;
}

export function renderPicker(fieldset, catalog, selection) {
  const host = fieldset.querySelector(".model-picker-fields");
  host.replaceChildren();
  host.onchange = null;
  if (!catalog) {
    host.textContent = "Model catalog unavailable. Inherited routes remain in use.";
    return;
  }
  const primary = document.createElement("div");
  primary.className = "model-route-grid";
  const more = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "More phases";
  more.append(summary);
  const extra = document.createElement("div");
  extra.className = "model-route-grid";
  for (const phase of catalog.phases || []) {
    (primaryPhases.has(phase) ? primary : extra).append(phaseRow(phase, catalog, selection));
  }
  more.append(extra);
  const advanced = document.createElement("details");
  const advancedTitle = document.createElement("summary");
  advancedTitle.textContent = "Advanced agent routes";
  const rows = document.createElement("div");
  rows.className = "agent-routes";
  function refreshInherited() {
    const { phases } = readPicker(fieldset);
    for (const row of rows.children) {
      const phase = row.querySelector(".agent-phase").value;
      const agent = row.querySelector(".agent-id").value;
      const role = catalog.agent_roles?.[agent];
      const inherited = phases[phase] || selection.role_defaults?.[role];
      row.querySelector(".model-route").options[0].textContent =
        `Inherited · ${inherited?.model || "configured role"}`;
    }
  }
  for (const [phase, agents] of Object.entries(selection.agents || {})) {
    for (const [agent, route] of Object.entries(agents)) {
      rows.append(agentRow(catalog, phase, agent, route.model));
    }
  }
  const add = document.createElement("button");
  add.type = "button";
  add.textContent = "Add agent route";
  add.addEventListener("click", () => {
    rows.append(agentRow(catalog));
    refreshInherited();
  });
  advanced.append(advancedTitle, rows, add);
  host.append(primary, more, advanced);
  host.onchange = refreshInherited;
  refreshInherited();
}

export function readPicker(fieldset) {
  const phases = {}, agents = {};
  for (const select of fieldset.querySelectorAll("select[data-phase]")) {
    if (select.value) phases[select.dataset.phase] = { model: select.value, provider: "ollama" };
  }
  for (const row of fieldset.querySelectorAll(".agent-route-row")) {
    const phase = row.querySelector(".agent-phase").value;
    const agent = row.querySelector(".agent-id").value;
    const model = row.querySelector(".model-route").value;
    if (phase && agent && model) {
      agents[phase] ||= {};
      agents[phase][agent] = { model, provider: "ollama" };
    }
  }
  return { phases, agents };
}
