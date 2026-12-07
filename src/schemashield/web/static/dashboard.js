"use strict";

const get = (id) => document.getElementById(id);
const integer = new Intl.NumberFormat("en");
const decimal = new Intl.NumberFormat("en", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const compactNumber = new Intl.NumberFormat("en", {notation: "compact", maximumFractionDigits: 2});
const numeric = (value) => typeof value === "number" || (typeof value === "string" && /^-?\d+(\.\d+)?$/.test(value));

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function formatValue(value) {
  if (value === null) return "—";
  if (numeric(value)) return String(value).includes(".") ? decimal.format(value) : integer.format(value);
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function formatHeading(name) {
  return name.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function enableThemeToggle() {
  const toggle = get("theme-toggle");
  if (!toggle) return;
  const mediaDark = window.matchMedia("(prefers-color-scheme: dark)");
  const explicitTheme = () => {
    const theme = document.documentElement.dataset.theme;
    return theme === "light" || theme === "dark" ? theme : null;
  };
  const currentTheme = () => explicitTheme() || (mediaDark.matches ? "dark" : "light");
  toggle.setAttribute("aria-pressed", String(currentTheme() === "dark"));
  toggle.addEventListener("click", () => {
    const next = currentTheme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    toggle.setAttribute("aria-pressed", String(next === "dark"));
    try { localStorage.setItem("schemashield-theme", next); } catch (_) { /* per-viewer convenience only */ }
  });
}

const GUARD_STEPS_WITH_GENERATE = ["generate", "policy", "preflight", "execute"];
const GUARD_STEPS_DIRECT = ["policy", "preflight", "execute"];

function renderGuardTrace(result) {
  const trace = get("guard-trace");
  if (!trace) return;
  if (!result || result.source === "catalog") {
    trace.hidden = true;
    return;
  }
  const hasGenerate = result.source === "question";
  const order = hasGenerate ? GUARD_STEPS_WITH_GENERATE : GUARD_STEPS_DIRECT;
  const failedAt = {
    model_error: "generate", rejected: "policy",
    invalid_sql: result.parsed ? "preflight" : "policy",
    execution_error: "execute", execution_limit: "execute", database_error: "execute",
  }[result.status] ?? null;
  // A generated read-only draft (source "question", status "ok") stops before Execute
  // by design -- it is validated but not yet run. A generated write statement (DML/DDL)
  // skips policy/preflight entirely during preview, so it stops at Policy check instead,
  // left pending rather than falsely marked passed; Run will apply the real policy.
  const deferredAt = !failedAt && hasGenerate && result.status === "ok"
    ? (result.is_read_only === false ? "policy" : "execute")
    : null;
  const stopAt = failedAt ?? deferredAt;
  const reached = stopAt ? order.indexOf(stopAt) : order.length;
  trace.hidden = false;
  trace.querySelectorAll(".guard-step").forEach((el) => {
    const step = el.dataset.step;
    if (step === "generate" && !hasGenerate) {
      el.hidden = true;
      return;
    }
    el.hidden = false;
    const index = order.indexOf(step);
    el.dataset.state = index < reached ? "pass" : index === reached && failedAt ? "fail" : "pending";
  });
}

function showGuardTraceLoading() {
  const trace = get("guard-trace");
  if (!trace) return;
  trace.hidden = false;
  trace.querySelectorAll(".guard-step").forEach((el) => {
    el.hidden = false;
    el.dataset.state = "active";
  });
}

function enableSchemaSearch() {
  const input = get("table-search");
  if (!input) return;
  input.addEventListener("input", () => {
    const words = input.value.toLowerCase().split(/[_\s]+/).filter(Boolean);
    let hits = 0;
    document.querySelectorAll(".table-group").forEach((group) => {
      let visible = 0;
      group.querySelectorAll("[data-table-name]").forEach((link) => {
        const match = words.every((word) => link.dataset.tableName.includes(word));
        link.hidden = !match;
        if (match) visible += 1;
      });
      hits += visible;
      group.hidden = visible === 0;
    });
    get("no-tables").hidden = hits > 0;
  });
}

function formatLogTimes() {
  const format = new Intl.DateTimeFormat("en-GB", {dateStyle: "medium", timeStyle: "short", timeZone: "Europe/Paris"});
  document.querySelectorAll("time[datetime]").forEach((item) => {
    item.textContent = format.format(new Date(item.dateTime));
  });
}

function createResultsPanel() {
  const initialData = get("initial-result");
  if (!initialData) return null;

  const state = {result: JSON.parse(initialData.textContent), pane: "table", sort: null, page: 0, busy: false};
  const pageSize = 10;
  const table = get("results-table");
  const reportButtons = [...document.querySelectorAll("[data-report]")];
  const controls = [get("run-generated-sql"), get("export-csv"), ...reportButtons];
  const history = [];
  const historyPanel = get("history-panel");
  const historyList = get("history-list");
  const timeFormat = new Intl.DateTimeFormat("en", {hour: "numeric", minute: "2-digit"});

  const historyRowCap = 10;

  function buildHistoryEntry(entry) {
    const failed = entry.status !== "ok";
    const isDraft = entry.source === "question" && !failed;
    const rows = entry.rows || [];
    const columns = entry.columns || [];
    const details = node("details", undefined, "history-entry");

    const summary = node("summary");
    summary.append(
      node("span", entry.title, "history-entry-title"),
      node("span", failed ? "Issue" : isDraft ? "Not run" : "Completed",
        `badge ${failed ? "badge-red" : isDraft ? "badge-blue" : "badge-green"}`),
      node("span", timeFormat.format(entry.ranAt), "history-item-meta"),
    );
    details.append(summary);

    const body = node("div", undefined, "history-entry-body");

    if (failed) {
      body.append(node("p", entry.reason || "The query could not complete.", "result-error"));
    } else if (entry.sql) {
      const pane = node("div", undefined, "sql-pane");
      pane.append(node("pre", entry.sql));
      body.append(pane);
    }

    if (isDraft) {
      body.append(node("p", entry.is_read_only === false
        ? "Write statement -- not run, and the read-only policy will block it." : "Not run yet.", "muted history-entry-more"));
    } else if (!failed && rows.length) {
      const scroll = node("div", undefined, "table-scroll");
      const resultsTable = node("table");
      const headRow = node("tr");
      columns.forEach((column) => headRow.append(node("th", formatHeading(column))));
      const thead = node("thead");
      thead.append(headRow);
      const tbody = node("tbody");
      rows.slice(0, historyRowCap).forEach((row) => {
        const tr = node("tr");
        row.forEach((value) => tr.append(node("td", formatValue(value))));
        tbody.append(tr);
      });
      resultsTable.append(thead, tbody);
      scroll.append(resultsTable);
      body.append(scroll);
      if (rows.length > historyRowCap) {
        body.append(node("p", `+${integer.format(rows.length - historyRowCap)} more row${rows.length - historyRowCap === 1 ? "" : "s"}`, "muted history-entry-more"));
      }
    } else if (!failed && entry.source !== "catalog") {
      body.append(node("p", "The query returned no matching rows.", "muted history-entry-more"));
    }

    const actions = node("div", undefined, "history-entry-actions");
    const openButton = node("button", "Open in results panel", "link-button");
    openButton.type = "button";
    openButton.addEventListener("click", (event) => {
      event.preventDefault();
      if (state.busy) return;
      state.result = entry;
      state.pane = "table";
      state.sort = null;
      state.page = 0;
      render();
      get("results").scrollIntoView({block: "start", behavior: "smooth"});
    });
    actions.append(openButton);
    body.append(actions);
    details.append(body);
    return details;
  }

  function renderHistory() {
    if (!historyList) return;
    const entries = history.filter((entry) => entry !== state.result);
    historyPanel.hidden = entries.length === 0;
    historyList.replaceChildren(...entries.map(buildHistoryEntry));
  }

  function renderChart(result) {
    const chart = get("result-chart");
    chart.replaceChildren();
    const rows = result.report === "regional_revenue" ? (result.rows || []).filter((row) => row[3] === 1) : [];
    chart.hidden = state.pane !== "table" || rows.length === 0;
    if (chart.hidden) return;
    const max = Math.max(...rows.map((row) => Number(row[2])));
    chart.append(node("h3", "Leading category net sales by region"));
    const bars = node("div", undefined, "bars");
    rows.forEach(([region, category, value]) => {
      const line = node("div", undefined, "bar-row");
      const track = node("div", undefined, "bar-track");
      const fill = node("div", undefined, "bar-fill");
      fill.style.width = `${max > 0 ? 100 * Number(value) / max : 0}%`;
      track.append(fill);
      line.append(node("span", region), track, node("span", compactNumber.format(value), "bar-value"));
      line.title = `${region} · ${category} · ${decimal.format(value)}`;
      line.setAttribute("aria-label", line.title);
      bars.append(line);
    });
    chart.append(bars);
  }

  function resultRows() {
    const rows = state.result.rows || [];
    if (!state.sort) return rows;
    const {column, direction} = state.sort;
    return [...rows].sort((left, right) => {
      const a = left[column], b = right[column];
      if (a === null || b === null) return a === b ? 0 : (a === null ? 1 : -1);
      const compare = numeric(a) && numeric(b) ? Number(a) - Number(b) : String(a).localeCompare(String(b));
      return direction * compare;
    });
  }

  function render() {
    const result = state.result;
    if (!result) return;
    get("results").hidden = false;
    const rows = resultRows();
    const columns = result.columns || [];
    const failed = result.status !== "ok";
    const isDraft = result.source === "question" && !failed;
    const inTable = state.pane === "table";
    get("result-title").textContent = result.title;
    get("result-description").textContent = result.description;
    get("result-description").hidden = !result.description;
    get("result-source").textContent = {
      report: "Saved report", question: isDraft ? "Generated SQL (not run)" : "Generated query",
      sql: "Direct SQL", catalog: "Catalog lookup",
    }[result.source];
    get("row-count").textContent = failed || isDraft ? "" : `${integer.format(rows.length)} ${rows.length === 1 ? "row" : "rows"}`;
    get("result-error").textContent = result.reason || "The query could not complete.";
    get("result-error").hidden = !failed;
    get("draft-note").textContent = result.is_read_only === false
      ? "This is a write statement. It has not been checked or run -- the read-only policy will block it if you press Run."
      : "This SQL has not been run yet. Review it, then run it against the database.";
    get("draft-note").hidden = !isDraft;
    get("run-generated-sql").hidden = !isDraft;
    get("result-sql").textContent = result.sql || (result.source === "catalog"
      ? "This lookup used the live data dictionary." : "No SQL was returned.");
    const catalogLink = get("catalog-link");
    catalogLink.hidden = !result.catalog_table && !result.list_tables;
    catalogLink.href = result.catalog_table ? `/schema?table=${encodeURIComponent(result.catalog_table)}` : "/schema";
    catalogLink.textContent = result.catalog_table ? "Open table" : "Browse schema";
    get("export-csv").hidden = isDraft;
    get("export-csv").disabled = failed || !rows.length;
    get("result-tools").hidden = isDraft;
    get("pane-table").hidden = !inTable || isDraft;
    get("pane-sql").hidden = inTable && !isDraft;
    get("result-footer").hidden = !inTable || isDraft || rows.length <= pageSize;
    get("empty-rows").textContent = failed ? "No result was returned." : "The query returned no matching rows.";
    get("empty-rows").hidden = rows.length > 0;
    table.hidden = !rows.length;
    reportButtons.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.report === result.report)));
    document.querySelectorAll("[data-pane]").forEach((button) => {
      const selected = button.dataset.pane === state.pane;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });

    const numberColumns = columns.map((_, index) => rows.some((row) => numeric(row[index])));
    const headings = node("tr");
    columns.forEach((column, index) => {
      const heading = node("th", undefined, numberColumns[index] ? "numeric" : undefined);
      heading.scope = "col";
      const button = node("button", formatHeading(column));
      button.type = "button";
      if (state.sort?.column === index) {
        const ascending = state.sort.direction === 1;
        heading.setAttribute("aria-sort", ascending ? "ascending" : "descending");
        button.append(ascending ? " ▴" : " ▾");
      }
      button.addEventListener("click", () => {
        state.sort = {column: index, direction: state.sort?.column === index ? -state.sort.direction : 1};
        state.page = 0;
        render();
        table.tHead.rows[0].cells[index].querySelector("button").focus();
      });
      heading.append(button);
      headings.append(heading);
    });
    table.tHead.replaceChildren(headings);

    const start = state.page * pageSize;
    const stop = Math.min(start + pageSize, rows.length);
    table.tBodies[0].replaceChildren(...rows.slice(start, stop).map((row) => {
      const tr = node("tr");
      row.forEach((value, index) => {
        const cell = node("td", formatValue(value), numberColumns[index] ? "numeric" : undefined);
        if (result.list_tables && columns[index] === "table_name") {
          const link = node("a", value);
          link.href = `/schema?table=${encodeURIComponent(value)}`;
          cell.replaceChildren(link);
        }
        tr.append(cell);
      });
      return tr;
    }));
    get("page-indicator").textContent = `${start + 1}–${stop} of ${integer.format(rows.length)}`;
    get("previous-page").disabled = state.page === 0;
    get("next-page").disabled = stop === rows.length;
    renderChart(result);
    renderGuardTrace(result);
    renderHistory();
  }

  function showSkeleton() {
    const columnCount = Math.max(state.result?.columns?.length || 3, 1);
    get("empty-rows").hidden = true;
    get("result-footer").hidden = true;
    get("result-error").hidden = true;
    get("result-chart").hidden = true;
    table.hidden = false;
    showGuardTraceLoading();
    table.tBodies[0].replaceChildren(...Array.from({length: 4}, () => {
      const tr = node("tr", undefined, "skeleton-row");
      for (let column = 0; column < columnCount; column++) {
        const td = node("td");
        const bar = node("span", undefined, "skeleton-bar");
        bar.style.width = `${40 + Math.random() * 50}%`;
        td.append(bar);
        tr.append(td);
      }
      return tr;
    }));
  }

  async function run(url, data, announcement) {
    if (state.busy) return;
    state.busy = true;
    controls.forEach((control) => { control.disabled = true; });
    get("activity").textContent = announcement;
    get("results").setAttribute("aria-busy", "true");
    showSkeleton();
    try {
      const response = await fetch(url, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "The request failed.");
      result.ranAt = new Date();
      history.unshift(result);
      history.length = Math.min(history.length, 25);
      Object.assign(state, {result, pane: "table", sort: null, page: 0});
      render();
      get("activity").textContent = result.status !== "ok" ? "The query needs attention. See the result panel."
        : result.source === "question" ? "SQL generated. Review it, then run it." : "Results ready.";
      if (window.matchMedia("(max-width: 935px)").matches) get("results").scrollIntoView({block: "start"});
    } catch (error) {
      get("activity").textContent = error instanceof Error ? error.message : "Dashboard request failed.";
      render();
    } finally {
      controls.forEach((control) => { control.disabled = false; });
      get("results").removeAttribute("aria-busy");
      state.busy = false;
    }
  }

  reportButtons.forEach((button) => button.addEventListener("click", () => {
    run(`/api/reports/${encodeURIComponent(button.dataset.report)}`, {}, "Running saved SQL…");
  }));
  document.querySelectorAll("[data-pane]").forEach((button) => button.addEventListener("click", () => {
    state.pane = button.dataset.pane;
    render();
  }));
  get("previous-page").addEventListener("click", () => { state.page -= 1; render(); });
  get("next-page").addEventListener("click", () => { state.page += 1; render(); });
  get("export-csv").addEventListener("click", () => {
    const escape = (value) => {
      let text = value === null ? "" : String(value);
      if (!numeric(value) && /^[\s]*[=+@-]|^[\t\r\n]/.test(text)) text = "'" + text;
      return '"' + text.replaceAll('"', '""') + '"';
    };
    const csv = [state.result.columns, ...resultRows()].map((row) => row.map(escape).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
    const link = node("a");
    link.href = url;
    link.download = (state.result.report || "query-results") + ".csv";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  if (state.result) render();
  return {run, controls, state};
}

function wireComposer(panel) {
  const form = get("question-form");
  if (!form) return;
  const textarea = get("question");
  const drafts = {question: "", sql: ""};
  let mode = "question";
  const inputModes = [...document.querySelectorAll("[data-input-mode]")];
  panel.controls.push(get("run-question"), get("list-tables"), ...inputModes);

  function changeInputMode(nextMode) {
    if (nextMode === mode) return;
    drafts[mode] = textarea.value;
    mode = nextMode;
    const sqlMode = mode === "sql";
    get("input-label").textContent = sqlMode ? "Read-only SQL" : "Business question";
    get("run-question").setAttribute("aria-label", sqlMode ? "Run SQL" : "Generate SQL");
    textarea.placeholder = sqlMode ? "SELECT count(*) FROM enterprise.carriers;" : "How many sales orders are there?";
    textarea.maxLength = sqlMode ? 12000 : 1600;
    textarea.dataset.mode = mode;
    textarea.value = drafts[mode];
    inputModes.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.inputMode === mode)));
    get("question-examples").hidden = sqlMode;
    get("sql-examples").hidden = !sqlMode;
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = textarea.value.trim();
    if (mode === "sql") {
      if (input) panel.run("/api/sql", {sql: input}, "Checking and running SQL…");
      else get("activity").textContent = "Enter a read-only SQL statement.";
    } else if (input) {
      panel.run("/api/ask", {question: input}, "Generating SQL…");
    } else {
      get("activity").textContent = "Enter a business question.";
    }
  });
  inputModes.forEach((button) => button.addEventListener("click", () => changeInputMode(button.dataset.inputMode)));
  get("list-tables").addEventListener("click", () => {
    panel.run("/api/ask", {question: "List all tables"}, "Loading the data dictionary…");
  });
  get("run-generated-sql").addEventListener("click", () => {
    panel.run("/api/sql", {sql: panel.state.result.sql}, "Running the generated SQL…");
  });
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  document.querySelectorAll("[data-example]").forEach((button) => button.addEventListener("click", () => {
    textarea.value = button.dataset.example;
    textarea.focus();
  }));
}

enableSchemaSearch();
formatLogTimes();
const resultsPanel = createResultsPanel();
if (resultsPanel) wireComposer(resultsPanel);
enableThemeToggle();
