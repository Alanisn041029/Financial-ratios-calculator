const ratioLabels = {
  debtToEquity: "Debt-to-Equity",
  totalDebtRatio: "Total Debt Ratio",
  roe: "ROE",
  roa: "ROA",
  netProfitMargin: "Net Profit Margin",
  totalAssetsTurnover: "Total Assets Turnover",
  equityMultiplier: "Equity Multiplier",
  dupontRoe: "DuPont ROE",
};

const figureLabels = {
  revenue: "Revenue",
  net_income: "Net Income",
  total_assets: "Total Assets",
  total_equity: "Total Equity",
  total_debt: "Total Debt",
};

let companies = [];
const maxUploadFiles = 15;

const fileInput = document.querySelector("#fileInput");
const dropZone = document.querySelector("#dropZone");
const statusText = document.querySelector("#statusText");
const runMeta = document.querySelector("#runMeta");
const summaryGrid = document.querySelector("#summaryGrid");
const tableBody = document.querySelector("#resultsTable tbody");
const companyCount = document.querySelector("#companyCount");
const details = document.querySelector("#details");
const exportCsv = document.querySelector("#exportCsv");
const sampleData = document.querySelector("#sampleData");

fileInput.addEventListener("change", () => analyzeFiles(fileInput.files));
exportCsv.addEventListener("click", downloadCsv);
sampleData.addEventListener("click", loadExample);

["dragenter", "dragover"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragover");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragover");
  });
});

dropZone.addEventListener("drop", (event) => analyzeFiles(event.dataTransfer.files));

function safeDivide(numerator, denominator) {
  if (!isFiniteNumber(numerator) || !isFiniteNumber(denominator) || denominator === 0) return null;
  return numerator / denominator;
}

function average(current, prior) {
  if (!isFiniteNumber(current)) return null;
  if (!isFiniteNumber(prior)) return current;
  return (current + prior) / 2;
}

function recalc(company) {
  const v = company.values;
  const revenue = numberOrNull(v.revenue.current);
  const netIncome = numberOrNull(v.net_income.current);
  const assets = numberOrNull(v.total_assets.current);
  const priorAssets = numberOrNull(v.total_assets.prior);
  const equity = numberOrNull(v.total_equity.current);
  const priorEquity = numberOrNull(v.total_equity.prior);
  const debt = numberOrNull(v.total_debt.current);
  const avgAssets = average(assets, priorAssets);
  const avgEquity = average(equity, priorEquity);
  const npm = safeDivide(netIncome, revenue);
  const turnover = safeDivide(revenue, avgAssets);
  const multiplier = safeDivide(avgAssets, avgEquity);
  company.ratios = {
    debtToEquity: safeDivide(debt, equity),
    totalDebtRatio: safeDivide(debt, assets),
    roe: safeDivide(netIncome, avgEquity),
    roa: safeDivide(netIncome, avgAssets),
    netProfitMargin: npm,
    totalAssetsTurnover: turnover,
    equityMultiplier: multiplier,
    dupontRoe: [npm, turnover, multiplier].some((x) => x === null) ? null : npm * turnover * multiplier,
  };
}

function numberOrNull(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function isFiniteNumber(value) {
  return Number.isFinite(Number(value));
}

async function analyzeFiles(fileList) {
  const files = [...fileList].filter((file) => file.name.toLowerCase().endsWith(".pdf"));
  if (!files.length) {
    statusText.textContent = "Please choose one or more PDF files.";
    return;
  }
  if (files.length > maxUploadFiles) {
    statusText.textContent = `Please upload no more than ${maxUploadFiles} PDFs at once.`;
    runMeta.textContent = "";
    fileInput.value = "";
    return;
  }

  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));
  statusText.textContent = `Analyzing ${files.length} PDF${files.length === 1 ? "" : "s"}...`;
  runMeta.textContent = "This can take a little while for long annual reports.";

  const started = performance.now();
  try {
    const response = await fetch("/api/analyze", { method: "POST", body: formData });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Analysis failed.");
    companies = payload.results || [];
    companies.forEach(recalc);
    const seconds = ((performance.now() - started) / 1000).toFixed(1);
    const errorText = payload.errors?.length ? ` ${payload.errors.length} file(s) had errors.` : "";
    statusText.textContent = `Analyzed ${companies.length} compan${companies.length === 1 ? "y" : "ies"}.${errorText}`;
    runMeta.textContent = `Finished in ${seconds}s.`;
    render();
  } catch (error) {
    statusText.textContent = error.message;
    runMeta.textContent = "";
  } finally {
    fileInput.value = "";
  }
}

function formatRatio(value, key) {
  if (!isFiniteNumber(value)) return "-";
  if (key === "equityMultiplier" || key === "totalAssetsTurnover" || key === "debtToEquity") {
    return Number(value).toFixed(2) + "x";
  }
  return (Number(value) * 100).toFixed(2) + "%";
}

function formatFigure(value) {
  if (!isFiniteNumber(value)) return "";
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function inputNumber(value) {
  return isFiniteNumber(value) ? Number(value) : "";
}

function averageRatios() {
  const output = {};
  Object.keys(ratioLabels).forEach((key) => {
    const values = companies.map((company) => company.ratios[key]).filter(isFiniteNumber).map(Number);
    output[key] = values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
  });
  return output;
}

function render() {
  renderSummary();
  renderTable();
  renderDetails();
  companyCount.textContent = `${companies.length} compan${companies.length === 1 ? "y" : "ies"}`;
  exportCsv.disabled = companies.length === 0;
}

function renderSummary() {
  const averages = averageRatios();
  summaryGrid.innerHTML = Object.entries(ratioLabels)
    .map(([key, label]) => `<article class="metric"><span>Average ${label}</span><strong>${formatRatio(averages[key], key)}</strong></article>`)
    .join("");
}

function renderTable() {
  tableBody.innerHTML = companies
    .map((company) => {
      const warningCount = currentWarnings(company).length;
      const status = warningCount
        ? `<span class="status-warn">${warningCount} missing</span>`
        : `<span class="status-ok">Ready</span>`;
      return `
        <tr>
          <td>${escapeHtml(company.fileName)}</td>
          ${Object.keys(ratioLabels).map((key) => `<td>${formatRatio(company.ratios[key], key)}</td>`).join("")}
          <td>${status}</td>
        </tr>`;
    })
    .join("");
}

function renderDetails() {
  details.innerHTML = companies
    .map((company, companyIndex) => {
      const warnings = currentWarnings(company);
      return `
        <details class="company-card">
          <summary>
            <span>${escapeHtml(company.fileName)}</span>
            <span>${warnings.length ? `${warnings.length} missing figure(s)` : "All required figures found"}</span>
          </summary>
          <div class="figure-grid">
            ${Object.entries(figureLabels).map(([key, label]) => figureEditor(company, companyIndex, key, label)).join("")}
          </div>
          ${warnings.length ? `<div class="warning-list">${warnings.map(escapeHtml).join("<br>")}</div>` : ""}
        </details>`;
    })
    .join("");

  details.querySelectorAll("input[data-company]").forEach((input) => {
    input.addEventListener("input", (event) => {
      const target = event.currentTarget;
      const company = companies[Number(target.dataset.company)];
      const key = target.dataset.key;
      const period = target.dataset.period;
      company.values[key][period] = target.value === "" ? null : Number(target.value);
      recalc(company);
      renderSummary();
      renderTable();
    });
  });
}

function figureEditor(company, companyIndex, key, label) {
  const source = company.sources?.[key];
  const sourceText = source
    ? `Page ${source.page}, confidence ${source.confidence}%: ${escapeHtml(source.line)}`
    : "No source line found.";
  return `
    <div class="figure-field">
      <label>${label} - Current Year</label>
      <input data-company="${companyIndex}" data-key="${key}" data-period="current" type="number" step="any" value="${inputNumber(company.values[key].current)}" />
      <label>${label} - Prior Year</label>
      <input data-company="${companyIndex}" data-key="${key}" data-period="prior" type="number" step="any" value="${inputNumber(company.values[key].prior)}" />
      <div class="source">${sourceText}</div>
    </div>`;
}

function currentWarnings(company) {
  return Object.entries(figureLabels)
    .filter(([key]) => !isFiniteNumber(company.values[key].current))
    .map(([, label]) => `Missing ${label}`);
}

function downloadCsv() {
  const headers = ["File", ...Object.values(ratioLabels), ...Object.values(figureLabels).map((label) => `${label} Current`)];
  const rows = companies.map((company) => [
    company.fileName,
    ...Object.keys(ratioLabels).map((key) => company.ratios[key]),
    ...Object.keys(figureLabels).map((key) => company.values[key].current),
  ]);
  const averages = averageRatios();
  rows.push(["Average", ...Object.keys(ratioLabels).map((key) => averages[key]), ...Object.keys(figureLabels).map(() => "")]);
  const csv = [headers, ...rows].map((row) => row.map(csvCell).join(",")).join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "annual-report-ratio-results.csv";
  link.click();
  URL.revokeObjectURL(url);
}

function csvCell(value) {
  const text = value === null || value === undefined ? "" : String(value);
  return `"${text.replaceAll('"', '""')}"`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function loadExample() {
  companies = [
    {
      id: "example-alpha",
      fileName: "Example Manufacturing plc",
      pages: 120,
      values: {
        revenue: { current: 18300, prior: 17100 },
        net_income: { current: 1464, prior: 1322 },
        total_assets: { current: 24500, prior: 23100 },
        total_equity: { current: 9800, prior: 9100 },
        total_debt: { current: 7350, prior: 6900 },
      },
      sources: {},
      ratios: {},
      warnings: [],
    },
    {
      id: "example-beta",
      fileName: "Example Retail Holdings",
      pages: 98,
      values: {
        revenue: { current: 12600, prior: 11900 },
        net_income: { current: 756, prior: 702 },
        total_assets: { current: 15750, prior: 14900 },
        total_equity: { current: 5250, prior: 5100 },
        total_debt: { current: 4100, prior: 4050 },
      },
      sources: {},
      ratios: {},
      warnings: [],
    },
  ];
  companies.forEach(recalc);
  statusText.textContent = "Loaded example data.";
  runMeta.textContent = "Upload PDFs to replace it with real analysis.";
  render();
}

render();
