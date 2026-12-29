"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const state = {
  config: null,
  brief: null,
  run: null,
  polling: null,
  selectedSourceId: null,
  sourceFilter: "all",
  sourceQuery: "",
  viewingHistory: false,
  clock: null,
};
const HISTORY_KEY = "open-researcher-history-v1";
const HISTORY_LIMIT = 12;
const HISTORY_MAX_BYTES = 2_000_000;
const stages = ["brief", "searching", "coverage", "drafting"];
const terminalStatuses = new Set(["completed", "failed", "cancelled"]);

function textNode(tag, text, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = text;
  return node;
}

function safeLink(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password ? url : null;
  } catch {
    return null;
  }
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
  } catch {
    throw new Error("The local research server could not be reached. Check that it is still running.");
  }
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("The research server returned an invalid response.");
  }
  if (!response.ok) throw new Error(payload.error || `The request failed (HTTP ${response.status}).`);
  return payload;
}

function setError(id, message) {
  const node = $(`#${id}`);
  node.textContent = message;
  node.hidden = !message;
}

function requestPayload() {
  return {
    question: $("#question").value.trim(),
    scope: $("#scope").value.trim(),
    depth: $("#depth").value,
    date_from: $("#date-from").value,
    date_to: $("#date-to").value,
    source_types: $$('input[name="source-type"]:checked').map((input) => input.value),
  };
}

function providersReady() {
  return Boolean(state.config?.search_configured && state.config?.model_configured);
}

function renderConfig(config) {
  state.config = config;
  const searchReady = Boolean(config.search_configured);
  const modelReady = Boolean(config.model_configured);
  $("#search-indicator").classList.toggle("ready", searchReady);
  $("#model-indicator").classList.toggle("ready", modelReady);
  $("#search-state").textContent = searchReady ? "Connected" : "Not set";
  $("#model-state").textContent = modelReady ? `Ready · ${config.model_name}` : "Not set";
  $("#search-state").classList.toggle("ready", searchReady);
  $("#model-state").classList.toggle("ready", modelReady);
  const configured = searchReady && modelReady;
  $("#provider-status-title").textContent = configured
    ? "Research providers are ready"
    : "Connect providers to begin real research";
  $("#provider-status-copy").textContent = configured
    ? `${config.search_provider} search · ${config.model_provider} · History stays in this browser`
    : "No sample results are shown when a provider is unavailable.";
  $("#provider-setup").open = !configured;
  $("#plan-button").disabled = !configured;
  if (!configured) {
    $("#form-error").textContent =
      "Add provider credentials in your terminal and restart the local app to enable research.";
    $("#form-error").hidden = false;
  } else if ($("#form-error").textContent.includes("provider")) {
    setError("form-error", "");
  }
}

function currentDateRange() {
  const from = $("#date-from").value;
  const to = $("#date-to").value;
  return { from, to };
}

function renderBrief(brief) {
  state.brief = structuredClone(brief);
  const editor = $("#brief-editor");
  editor.replaceChildren();
  editor.append(
    createTextEditor("title", "Brief title", brief.title, false, "full"),
    createTextEditor("scope", "Scope", brief.scope || "", false, "full"),
    createListEditor("subquestions", "Key subquestions", brief.subquestions),
    createListEditor("search_queries", "Search plan", brief.search_queries),
  );
  $("#brief-panel").hidden = false;
  $("#brief-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

function createTextEditor(key, label, value, multiline, className = "") {
  const wrapper = document.createElement("div");
  wrapper.className = `editor-field ${className}`.trim();
  const id = `brief-${key}`;
  const labelNode = textNode("label", label);
  labelNode.htmlFor = id;
  const field = document.createElement(multiline ? "textarea" : "input");
  field.id = id;
  field.name = key;
  field.maxLength = key === "title" ? 120 : 500;
  field.value = value;
  if (key === "scope") field.placeholder = "No extra scope";
  wrapper.append(labelNode, field);
  return wrapper;
}

function createListEditor(key, label, items) {
  const wrapper = document.createElement("div");
  wrapper.className = "editor-field";
  wrapper.append(textNode("span", label, "editor-label"));
  const list = document.createElement("div");
  list.className = "editor-list";
  list.dataset.key = key;
  const maxItems = key === "search_queries" ? 4 : 5;
  const addLabel = key === "search_queries" ? "Add search query" : "Add subquestion";
  const addButton = textNode("button", `+ ${addLabel}`, "editor-list-add");
  addButton.type = "button";
  const refresh = () => {
    const rows = $$(".editor-list-row", list);
    rows.forEach((row, index) => {
      $(".editor-list-row-number", row).textContent = String(index + 1).padStart(2, "0");
      const remove = $(".editor-list-remove", row);
      remove.setAttribute("aria-label", `Remove ${label.toLowerCase()} ${index + 1}`);
    });
    addButton.disabled = rows.length >= maxItems;
    addButton.title = addButton.disabled ? `A maximum of ${maxItems} items is allowed.` : "";
  };
  const addRow = (item = "") => {
    const row = document.createElement("div");
    row.className = "editor-list-row";
    row.append(textNode("span", "", "editor-list-row-number"));
    const input = document.createElement("input");
    input.value = item;
    input.maxLength = 240;
    input.setAttribute("aria-label", label);
    const remove = textNode("button", "×", "editor-list-remove");
    remove.type = "button";
    remove.addEventListener("click", () => {
      row.remove();
      refresh();
    });
    row.append(input, remove);
    list.append(row);
    refresh();
    return row;
  };
  items.slice(0, maxItems).forEach((item) => addRow(item));
  addButton.addEventListener("click", () => {
    if ($$(".editor-list-row", list).length < maxItems) {
      const row = addRow();
      $("input", row).focus();
    }
  });
  wrapper.append(list, addButton);
  return wrapper;
}

function readEditedBrief() {
  const originalRequest = requestPayload();
  const questions = $$('[data-key="subquestions"] input').map((input) => input.value.trim()).filter(Boolean);
  const queries = $$('[data-key="search_queries"] input').map((input) => input.value.trim()).filter(Boolean);
  return {
    question: originalRequest.question,
    title: $("#brief-title").value.trim(),
    scope: $("#brief-scope").value.trim(),
    depth: originalRequest.depth,
    date_from: originalRequest.date_from,
    date_to: originalRequest.date_to,
    source_types: originalRequest.source_types,
    subquestions: questions,
    search_queries: queries,
  };
}

function setSteps(stage) {
  const currentIndex = stages.indexOf(stage);
  $$(".process-step").forEach((step) => {
    const index = stages.indexOf(step.dataset.stage);
    step.classList.toggle("current", index === currentIndex);
    step.classList.toggle("done", currentIndex > index || stage === "complete");
    const stateLabel = $(".step-state", step);
    stateLabel.textContent = index === currentIndex ? "IN PROGRESS" : currentIndex > index || stage === "complete" ? "DONE" : "WAITING";
  });
}

function sourceLabel(source) {
  const link = safeLink(source.url);
  return link ? link.hostname.replace(/^www\./, "") : source.publisher || "Unknown publisher";
}

function sourceNumber(sourceId) {
  const index = (state.run?.sources || []).findIndex((source) => source.id === sourceId);
  return index < 0 ? "?" : String(index + 1).padStart(2, "0");
}

function allFindings() {
  const report = state.run?.report;
  return [...(report?.findings || []), ...(report?.disagreements || [])];
}

function claimsForSource(sourceId) {
  return allFindings().flatMap((finding) =>
    finding.citations
      .filter((citation) => citation.source_id === sourceId)
      .map((citation) => ({ claim: finding.claim, quote: citation.quote })),
  );
}

function markdownText(value) {
  return String(value).replace(/\r?\n/g, " ").replace(/([\\`*_{}\[\]()#+.!|>~-])/g, "\\$1");
}

function markdownCode(value) {
  const text = String(value);
  const longestFence = Math.max(0, ...(text.match(/`+/g) || []).map((part) => part.length));
  const fence = "`".repeat(Math.max(3, longestFence + 1));
  return `${fence}text\n${text}\n${fence}`;
}

function renderSources() {
  const list = $("#source-list");
  list.replaceChildren();
  const allSources = state.run?.sources || [];
  $("#source-count").textContent = String(allSources.length);
  if (!allSources.length) {
    list.append(textNode("p", "Search results will appear here as they arrive.", "source-empty"));
  }
  const cited = new Set(allFindings().flatMap((finding) => finding.citations.map((citation) => citation.source_id)));
  const query = state.sourceQuery.toLowerCase();
  const sources = allSources.filter((source) => {
    if (state.sourceFilter === "cited" && !cited.has(source.id)) return false;
    if (state.sourceFilter === "caveats" && !source.flags?.length) return false;
    if (!query) return true;
    return [source.title, source.publisher, source.excerpt].some((field) => String(field || "").toLowerCase().includes(query));
  });
  if (allSources.length && !sources.length) {
    list.append(textNode("p", "No sources match this filter.", "source-empty"));
  }
  sources.forEach((source) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `source-card${state.selectedSourceId === source.id ? " selected" : ""}`;
    button.setAttribute("aria-label", `Inspect source: ${source.title}`);
    button.addEventListener("click", () => selectSource(source.id));
    const top = document.createElement("span");
    top.className = "source-card-top";
    top.append(textNode("span", sourceLabel(source)), textNode("span", source.published_at || "Date not provided"));
    button.append(top, textNode("strong", source.title));
    const bottom = document.createElement("span");
    bottom.className = "source-card-bottom";
    bottom.append(
      textNode("span", `${source.queries?.length || 1} search${source.queries?.length === 1 ? "" : "es"}`),
      textNode("span", cited.has(source.id) ? `Cited · rank ${source.rank_score.toFixed(2)}` : `Rank ${source.rank_score.toFixed(2)}`),
    );
    button.append(bottom);
    if (source.flags?.length) button.append(textNode("span", flagText(source), "source-flags"));
    list.append(button);
  });
}

const FLAG_LABELS = {
  undated: "No publication date",
  possible_injection: "Contains AI-directed instructions (ignored)",
};

function flagText(source) {
  return (source.flags || []).map((flag) => FLAG_LABELS[flag] || flag).join(" · ");
}

function usageText(usage) {
  if (!usage) return "";
  return `${usage.search_calls} search call${usage.search_calls === 1 ? "" : "s"} (${usage.failed_searches} failed) · ${usage.model_calls} model call${usage.model_calls === 1 ? "" : "s"} · ${usage.raw_results} results, ${usage.duplicate_results} duplicates merged, ${usage.rejected_results} rejected`;
}

function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

function renderStats(run) {
  const usage = run.usage || {};
  $("#stat-sources").textContent = String(run.sources.length);
  $("#stat-searches").textContent = String(usage.search_calls ?? 0);
  $("#stat-failed").textContent = usage.failed_searches ? `· ${usage.failed_searches} failed` : "";
  $("#stat-model").textContent = String(usage.model_calls ?? 0);
  $("#stat-dupes").textContent = String(usage.duplicate_results ?? 0);
  renderElapsed();
}

function renderElapsed() {
  const run = state.run;
  if (!run?.created_at) return;
  const end = terminalStatuses.has(run.status) ? new Date(run.updated_at) : new Date();
  $("#stat-time").textContent = formatDuration((end - new Date(run.created_at)) / 1000);
}

function selectSource(sourceId) {
  const source = state.run?.sources.find((item) => item.id === sourceId);
  if (!source) return;
  state.selectedSourceId = sourceId;
  renderSources();
  renderSourceInspector(source);
}

function renderSourceInspector(source) {
  const inspector = $("#source-inspector");
  inspector.replaceChildren();
  const head = document.createElement("div");
  head.className = "inspector-head";
  const meta = textNode("span", `${sourceLabel(source)} · ${source.published_at || "publication date not provided"}`, "inspector-source-meta");
  const link = safeLink(source.url);
  head.append(meta);
  if (link) {
    const anchor = textNode("a", "Open source ↗");
    anchor.href = link.href;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    head.append(anchor);
  }
  inspector.append(head, textNode("h3", source.title, "inspector-title"));
  inspector.append(textNode("p", source.excerpt, "inspector-quote"));
  if (source.flags?.length) {
    inspector.append(textNode("div", "Caveats", "inspector-label"));
    inspector.append(textNode("div", flagText(source), "inspector-claim"));
  }
  inspector.append(textNode("div", "How this source was ranked", "inspector-label"));
  const corroboration = source.rank_factors.independent_corroboration;
  inspector.append(textNode(
    "div",
    `Relevance ${source.rank_factors.search_relevance.toFixed(2)} · recency ${source.rank_factors.publication_recency.toFixed(2)} · domain signal ${source.rank_factors.domain_signal.toFixed(2)} · ${corroboration === undefined ? "publisher diversity pending" : `publisher diversity ${corroboration.toFixed(2)}`} · overall ${source.rank_score.toFixed(2)}.`,
    "inspector-claim",
  ));
  inspector.append(textNode(
    "div",
    corroboration === undefined
      ? "Collection rank: 60% relevance, 20% recency, 20% domain signal."
      : "Final rank: 45% relevance, 15% recency, 15% domain signal, 25% co-cited publisher-domain diversity. Domain diversity is a heuristic, not proof of independence.",
    "inspector-claim",
  ));
  const claims = claimsForSource(source.id);
  inspector.append(textNode("div", `Claims citing this excerpt · ${claims.length}`, "inspector-label"));
  if (!claims.length) {
    inspector.append(textNode("p", "No final report claim cites this source yet.", "source-empty"));
  } else {
    claims.forEach((item) => {
      const claim = document.createElement("div");
      claim.className = "inspector-claim";
      claim.append(textNode("strong", item.claim));
      claim.append(textNode("span", `Exact retrieved excerpt: “${item.quote}”`));
      inspector.append(claim);
    });
  }
}

function renderWarnings(container, warnings) {
  container.replaceChildren();
  container.hidden = !warnings?.length;
  if (!warnings?.length) return;
  container.append(textNode("strong", "Some steps were incomplete."));
  const list = document.createElement("ul");
  warnings.forEach((warning) => list.append(textNode("li", warning)));
  container.append(list);
}

function renderRun(run) {
  state.run = run;
  $("#run-panel").hidden = false;
  $("#run-id-short").textContent = `· ${run.id.slice(0, 8)}`;
  const labels = {
    queued: "Waiting to start",
    searching: "Gathering source evidence",
    coverage: "Checking coverage and gaps",
    drafting: "Writing the cited report",
    complete: "Research complete",
    completed: "Research complete",
    failed: "Run stopped",
    cancelled: "Run cancelled",
  };
  $("#run-heading").textContent = labels[run.stage] || labels[run.status] || "Research run";
  $("#run-message").textContent = run.message;
  const percent = run.progress.total
    ? Math.min(100, Math.round((run.progress.completed / run.progress.total) * 100))
    : 0;
  $(".progress-track").setAttribute("aria-valuenow", String(percent));
  $("#progress-fill").style.width = `${percent}%`;
  $("#progress-value").textContent = `${percent}%`;
  $("#progress-stage").textContent = run.stage === "coverage" ? "Evidence gaps" : run.stage === "drafting" ? "Report draft" : run.stage === "searching" ? "Search & collect" : "Run status";
  $("#pause-button").hidden = !["running", "queued"].includes(run.status);
  $("#resume-button").hidden = run.status !== "paused";
  $("#cancel-button").hidden = !["running", "queued", "paused", "cancelling"].includes(run.status);
  $("#pause-button").disabled = run.status !== "running";
  $("#cancel-button").disabled = run.status === "cancelling";
  const active = ["queued", "running", "paused", "cancelling"].includes(run.status);
  $("#plan-button").disabled = !providersReady() || active;
  $("#start-button").disabled = active;
  setSteps(run.stage);
  renderSources();
  if (state.selectedSourceId) {
    const source = run.sources.find((item) => item.id === state.selectedSourceId);
    if (source) renderSourceInspector(source);
  }
  renderWarnings($("#run-warnings"), run.warnings);
  $("#run-usage").textContent = usageText(run.usage);
  renderStats(run);
  $("#run-error").textContent = run.error || "";
  $("#run-error").hidden = !run.error;
  if (run.report) renderReport(run);
  if (terminalStatuses.has(run.status)) {
    stopPolling();
    if (run.status === "completed" && run.report && !state.viewingHistory) saveToHistory(run);
    $("#empty-run").hidden = run.status === "completed";
    if (run.status !== "completed") {
      $("#empty-title").textContent = run.status === "failed" ? "Research stopped" : "Run cancelled";
      $("#empty-copy").textContent = run.sources.length
        ? `${run.sources.length} source${run.sources.length === 1 ? "" : "s"} were retained in this session. Start another run with the same brief if you want to retry.`
        : "Start another run with the same brief if you want to retry.";
    }
    $("#retry-button").textContent = run.status === "failed" || run.status === "cancelled" ? "Research again" : "New question";
  }
}

function renderReport(run) {
  const report = run.report;
  $("#report-panel").hidden = false;
  $("#report-status").textContent = "CITATIONS MATCHED";
  $("#report-deck").textContent =
    `${report.findings.length} supported finding${report.findings.length === 1 ? "" : "s"} · ` +
    `${run.sources.length} retrieved source${run.sources.length === 1 ? "" : "s"} · ` +
    `${run.evidence.length} search excerpt${run.evidence.length === 1 ? "" : "s"}. ` +
    "Each displayed quote matches its retrieved excerpt; source accuracy and interpretation still need human review.";
  renderWarnings($("#report-warnings"), run.warnings);
  if (report.omitted_claims) {
    const omitted = textNode(
      "p",
      `${report.omitted_claims} draft claim${report.omitted_claims === 1 ? "" : "s"} were omitted because no quote matched a retrieved excerpt.`,
    );
    $("#report-warnings").hidden = false;
    $("#report-warnings").append(omitted);
  }
  const container = $("#report-findings");
  container.replaceChildren();
  report.findings.forEach((finding, index) => container.append(renderFinding(finding, index + 1, false)));
  const disagreementsSection = $("#disagreements-section");
  disagreementsSection.hidden = !report.disagreements.length;
  $("#report-disagreements").replaceChildren(
    ...report.disagreements.map((finding, index) => renderFinding(finding, index + 1, true)),
  );
  const questions = [...report.limitations, ...report.unanswered_questions];
  const limitationsSection = $("#limitations-section");
  limitationsSection.hidden = !questions.length;
  $("#report-open-questions").replaceChildren(
    ...report.limitations.map((item) => textNode("div", item, "report-list-item")),
    ...report.unanswered_questions.map((question) => {
      const row = textNode("div", question, "report-list-item follow-up-item");
      const button = textNode("button", "Research this →", "follow-up-button");
      button.type = "button";
      button.setAttribute("aria-label", `Start a new research question: ${question}`);
      button.addEventListener("click", () => startFollowUp(question));
      row.append(button);
      return row;
    }),
  );
  renderBibliography(run.sources);
}

function renderFinding(finding, index, disputed) {
  const article = document.createElement("article");
  article.className = "finding";
  article.append(textNode("div", `${disputed ? "Potential disagreement" : `Finding ${String(index).padStart(2, "0")}`} · ${finding.heading}`, "finding-kicker"));
  article.append(textNode("h3", finding.claim));
  if (finding.context) article.append(textNode("p", finding.context, "finding-context"));
  const publishers = new Set(
    finding.citations
      .map((citation) => state.run.sources.find((source) => source.id === citation.source_id)?.publisher)
      .filter(Boolean),
  );
  article.append(
    textNode(
      "p",
      publishers.size === 1
        ? "Uncertainty: limited corroboration · one publisher domain cited."
        : `Uncertainty: ${publishers.size} distinct publisher domains cited · independence is unverified.`,
      "finding-context support-signal",
    ),
  );
  const citations = document.createElement("div");
  citations.className = "citation-list";
  finding.citations.forEach((citation) => {
    const button = textNode("button", `Source ${sourceNumber(citation.source_id)} ↗`, "citation-button");
    button.type = "button";
    button.setAttribute("aria-label", `Open source ${sourceNumber(citation.source_id)} and inspect the exact excerpt`);
    button.addEventListener("click", () => {
      selectSource(citation.source_id);
      $("#source-inspector").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    citations.append(button);
  });
  article.append(citations);
  finding.citations.forEach((citation) => {
    const source = state.run.sources.find((item) => item.id === citation.source_id);
    const proof = textNode("blockquote", `“${citation.quote}”`);
    proof.className = "citation-proof";
    proof.append(textNode("span", ` — ${source?.title || "Retrieved source"} [${sourceNumber(citation.source_id)}]`));
    article.append(proof);
  });
  return article;
}

function renderBibliography(sources) {
  const list = $("#bibliography-list");
  list.replaceChildren();
  $("#bibliography-count").textContent = String(sources.length);
  sources.forEach((source) => {
    const row = document.createElement("div");
    row.className = "bibliography-item";
    row.append(textNode("span", `[${sourceNumber(source.id)}]`, "bibliography-number"));
    const title = document.createElement("div");
    const link = safeLink(source.url);
    if (link) {
      const anchor = textNode("a", source.title);
      anchor.href = link.href;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      title.append(anchor);
    } else {
      title.append(textNode("span", source.title));
    }
    title.append(textNode("span", `${source.publisher} · ${source.published_at || "publication date not provided"} · retrieved ${new Date(source.retrieved_at).toLocaleString()}`, "bibliography-meta"));
    const inspect = textNode("button", "Inspect");
    inspect.type = "button";
    inspect.className = "bibliography-inspect";
    inspect.addEventListener("click", () => {
      selectSource(source.id);
      $("#source-inspector").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    row.append(title, inspect);
    list.append(row);
  });
}

function buildMarkdown() {
  {
    const run = state.run;
    const sourceById = new Map(run.sources.map((source) => [source.id, source]));
    const lines = [
      `# ${markdownText(run.brief.title)}`,
      "",
      `> Research question: ${markdownText(run.brief.question)}`,
      "",
      `> Scope: ${markdownText(run.brief.scope || "Not specified")}`,
      "",
      `Generated ${new Date(run.report.generated_at).toLocaleString()} · ${run.sources.length} retrieved sources`,
      "",
      "## Findings",
      "",
    ];
    run.report.findings.forEach((finding) => {
      lines.push(`### ${markdownText(finding.heading)}`, "", markdownText(finding.claim), "");
      finding.citations.forEach((citation) => {
        const source = sourceById.get(citation.source_id);
        if (source) lines.push(markdownCode(citation.quote), "", `[${sourceNumber(source.id)}] ${markdownText(source.title)}`, "");
      });
    });
    if (run.report.disagreements.length) {
      lines.push("## Potential disagreements", "");
      run.report.disagreements.forEach((finding) => {
        lines.push(`- ${markdownText(finding.claim)} ${finding.citations.map((citation) => `[${sourceNumber(citation.source_id)}]`).join(" ")}`);
      });
      lines.push("");
    }
    const openItems = [...run.report.limitations, ...run.report.unanswered_questions];
    if (openItems.length) lines.push("## Limitations & unanswered questions", "", ...openItems.map((item) => `- ${markdownText(item)}`), "");
    if (run.warnings.length) lines.push("## Run warnings", "", ...run.warnings.map((item) => `- ${markdownText(item)}`), "");
    lines.push("## Sources", "");
    run.sources.forEach((source) => {
      const link = safeLink(source.url);
      const title = markdownText(source.title);
      const url = link ? link.href.replace(/[()]/g, (character) => character === "(" ? "%28" : "%29") : "";
      lines.push(`[${sourceNumber(source.id)}] ${link ? `[${title}](${url})` : title} — ${markdownText(source.publisher)}; published ${markdownText(source.published_at || "date not provided")}; retrieved ${markdownText(source.retrieved_at)}${source.flags?.length ? `; caveats: ${markdownText(flagText(source))}` : ""}`);
    });
    lines.push("", "---", "Citations were checked against retrieved excerpts. This does not independently verify source accuracy or model interpretation.");
    return lines.join("\n");
  }
}

function exportReport(format) {
  if (!state.run?.report) return;
  const json = format === "json";
  const content = json ? JSON.stringify(state.run, null, 2) : buildMarkdown();
  const mime = json ? "application/json" : "text/markdown";
  const extension = json ? "json" : "md";
  const blob = new Blob([content], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `open-research-${new Date().toISOString().slice(0, 10)}.${extension}`;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function copyReport() {
  if (!state.run?.report) return;
  const button = $("#copy-report");
  try {
    await navigator.clipboard.writeText(buildMarkdown());
    button.textContent = "Copied ✓";
  } catch {
    button.textContent = "Copy failed";
  }
  window.setTimeout(() => { button.textContent = "Copy"; }, 1800);
}

// ----- Local history (this browser only) -----
function readHistory() {
  try {
    const items = JSON.parse(window.localStorage.getItem(HISTORY_KEY) || "[]");
    return Array.isArray(items) ? items.filter((item) => item?.run?.id && item.run.report) : [];
  } catch {
    return [];
  }
}

function writeHistory(items) {
  let list = items.slice(0, HISTORY_LIMIT);
  while (list.length && JSON.stringify(list).length > HISTORY_MAX_BYTES) list = list.slice(0, -1);
  try {
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify(list));
  } catch {
    // Storage full or disabled: history is optional, research still works.
  }
  renderHistory();
}

function saveToHistory(run) {
  const items = readHistory().filter((item) => item.run.id !== run.id);
  items.unshift({ saved_at: new Date().toISOString(), run });
  writeHistory(items);
}

function renderHistory() {
  const items = readHistory();
  const panel = $("#history-panel");
  panel.hidden = !items.length;
  const list = $("#history-list");
  list.replaceChildren();
  items.forEach((item) => {
    const run = item.run;
    const row = document.createElement("div");
    row.className = "history-item";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "history-open";
    open.append(textNode("strong", run.brief.title));
    open.append(textNode("span", `${new Date(item.saved_at).toLocaleString()} · ${run.report.findings.length} findings · ${run.sources.length} sources`));
    open.addEventListener("click", () => openFromHistory(run.id));
    const remove = textNode("button", "Delete", "history-delete");
    remove.type = "button";
    remove.setAttribute("aria-label", `Delete saved report: ${run.brief.title}`);
    remove.addEventListener("click", () => writeHistory(readHistory().filter((entry) => entry.run.id !== run.id)));
    row.append(open, remove);
    list.append(row);
  });
}

function openFromHistory(runId) {
  if (state.run && !terminalStatuses.has(state.run.status)) {
    setError("form-error", "Finish or cancel the current research run before opening a saved report.");
    return;
  }
  const item = readHistory().find((entry) => entry.run.id === runId);
  if (!item) return;
  stopPolling();
  state.viewingHistory = true;
  state.selectedSourceId = null;
  $("#brief-panel").hidden = true;
  $("#empty-run").hidden = true;
  renderRun(item.run);
  $("#run-message").textContent = `Saved report from ${new Date(item.saved_at).toLocaleString()}. Sources and excerpts are as retrieved then.`;
  $("#report-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

function startFollowUp(question) {
  if (state.run && !terminalStatuses.has(state.run.status)) return;
  resetWorkspace();
  const field = $("#question");
  field.value = question.slice(0, 1000);
  $("#question-count").textContent = `${field.value.length} / 1000`;
  field.focus();
}

async function pollRun() {
  if (!state.run?.id) return;
  try {
    const run = await api(`/api/runs/${state.run.id}`);
    renderRun(run);
  } catch (error) {
    stopPolling();
    setError("run-error", error.message);
  }
}

function startPolling() {
  stopPolling();
  state.polling = window.setInterval(pollRun, 1200);
  state.clock = window.setInterval(renderElapsed, 1000);
}

function stopPolling() {
  if (state.polling) window.clearInterval(state.polling);
  if (state.clock) window.clearInterval(state.clock);
  state.polling = null;
  state.clock = null;
}

async function controlRun(action) {
  if (!state.run?.id) return;
  try {
    const run = await api(`/api/runs/${state.run.id}/${action}`, { method: "POST", body: "{}" });
    renderRun(run);
    if (!terminalStatuses.has(run.status)) startPolling();
  } catch (error) {
    setError("run-error", error.message);
  }
}

function resetWorkspace() {
  stopPolling();
  state.brief = null;
  state.run = null;
  state.selectedSourceId = null;
  state.viewingHistory = false;
  $("#brief-panel").hidden = true;
  $("#run-panel").hidden = true;
  $("#report-panel").hidden = true;
  $("#empty-run").hidden = true;
  $("#question-form").reset();
  $("#question-count").textContent = "0 / 1000";
  setSteps("brief");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

$("#question").addEventListener("input", (event) => {
  $("#question-count").textContent = `${event.target.value.length} / 1000`;
});

$("#question-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("form-error", "");
  setError("brief-error", "");
  if (state.run && !terminalStatuses.has(state.run.status)) {
    setError("form-error", "Finish or cancel the current research run before planning another.");
    return;
  }
  if (!providersReady()) {
    setError("form-error", "Connect both providers before planning real research.");
    $("#provider-setup").open = true;
    return;
  }
  const button = $("#plan-button");
  button.disabled = true;
  $("span", button).textContent = "Preparing brief…";
  try {
    const result = await api("/api/brief", {
      method: "POST",
      body: JSON.stringify(requestPayload()),
    });
    const dates = currentDateRange();
    const brief = result.brief;
    brief.date_from = dates.from;
    brief.date_to = dates.to;
    brief.source_types = requestPayload().source_types;
    brief.depth = requestPayload().depth;
    renderBrief(brief);
    setSteps("brief");
  } catch (error) {
    setError("form-error", error.message);
  } finally {
    button.disabled = !providersReady();
    $("span", button).textContent = "Shape a research brief";
  }
});

$("#edit-question-button").addEventListener("click", () => {
  $("#brief-panel").hidden = true;
  $("#question").focus();
});

$("#start-button").addEventListener("click", async () => {
  setError("brief-error", "");
  const button = $("#start-button");
  const brief = readEditedBrief();
  if (!brief.title || !brief.subquestions.length || !brief.search_queries.length) {
    setError("brief-error", "A title, at least one subquestion, and one search query are required.");
    return;
  }
  button.disabled = true;
  $("span", button).textContent = "Starting…";
  try {
    const run = await api("/api/runs", { method: "POST", body: JSON.stringify(brief) });
    state.selectedSourceId = null;
    state.viewingHistory = false;
    $("#report-panel").hidden = true;
    $("#empty-run").hidden = true;
    renderRun(run);
    setSteps("searching");
    startPolling();
    $("#run-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    setError("brief-error", error.message);
  } finally {
    button.disabled = false;
    $("span", button).textContent = "Start research";
  }
});

$("#pause-button").addEventListener("click", () => controlRun("pause"));
$("#resume-button").addEventListener("click", () => controlRun("resume"));
$("#cancel-button").addEventListener("click", () => controlRun("cancel"));
$("#export-md").addEventListener("click", () => exportReport("markdown"));
$("#export-json").addEventListener("click", () => exportReport("json"));
$("#copy-report").addEventListener("click", copyReport);
$("#print-report").addEventListener("click", () => window.print());
$("#history-clear").addEventListener("click", () => {
  if (window.confirm("Delete all saved reports from this browser? This cannot be undone.")) writeHistory([]);
});
$("#source-search").addEventListener("input", (event) => {
  state.sourceQuery = event.target.value.trim();
  renderSources();
});
$$(".chip[data-filter]").forEach((chip) => chip.addEventListener("click", () => {
  state.sourceFilter = chip.dataset.filter;
  $$(".chip[data-filter]").forEach((other) => other.classList.toggle("active", other === chip));
  renderSources();
}));
$("#question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    $("#question-form").requestSubmit();
  }
});
renderHistory();
$("#retry-button").addEventListener("click", () => {
  if (state.run && ["failed", "cancelled"].includes(state.run.status)) {
    $("#empty-run").hidden = true;
    $("#report-panel").hidden = true;
    $("#run-error").hidden = true;
    $("#start-button").click();
    return;
  }
  resetWorkspace();
});
$("#provider-button").addEventListener("click", () => {
  $("#provider-setup").open = true;
  $("#provider-setup").scrollIntoView({ behavior: "smooth", block: "center" });
});

api("/api/config")
  .then(renderConfig)
  .catch((error) => {
    $("#provider-status-title").textContent = "Local server connection unavailable";
    $("#provider-status-copy").textContent = error.message;
    $("#provider-setup").open = true;
  });
