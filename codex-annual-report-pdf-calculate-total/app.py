from __future__ import annotations

import json
import math
import os
import re
import uuid
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import default
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pdfplumber


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
UPLOAD_DIR = ROOT / "work" / "uploads"
OUTPUT_DIR = ROOT / "outputs"
MAX_UPLOAD_BYTES = 250 * 1024 * 1024
MAX_UPLOAD_FILES = 15


LABELS = {
    "revenue": [
        "revenue",
        "sales",
        "turnover",
        "net sales",
        "total revenue",
        "operating revenue",
    ],
    "net_income": [
        "profit for the year",
        "profit for the period",
        "net profit",
        "net income",
        "profit after tax",
        "earnings attributable",
        "profit attributable to owners",
        "profit attributable to equity holders",
    ],
    "total_assets": [
        "total assets",
    ],
    "total_equity": [
        "total equity",
        "shareholders' equity",
        "shareholders equity",
        "stockholders' equity",
        "stockholders equity",
        "total shareholders' equity",
        "total stockholders' equity",
        "equity attributable to owners",
        "total equity attributable",
    ],
    "total_debt": [
        "total debt",
        "total borrowings",
        "total loans and borrowings",
        "total interest-bearing borrowings",
        "interest-bearing loans and borrowings",
        "loans and borrowings",
        "borrowings",
        "bank borrowings",
        "debt securities",
    ],
}

DEBT_COMPONENT_LABELS = [
    "current borrowings",
    "non-current borrowings",
    "non current borrowings",
    "current loans and borrowings",
    "non-current loans and borrowings",
    "non current loans and borrowings",
    "short-term borrowings",
    "short term borrowings",
    "long-term borrowings",
    "long term borrowings",
    "short-term debt",
    "short term debt",
    "long-term debt",
    "long term debt",
    "lease liabilities",
    "bank loans",
]

STATEMENT_HINTS = [
    "statements of financial position",
    "statement of financial position",
    "balance sheet",
    "statements of profit or loss",
    "statement of profit or loss",
    "income statement",
    "statements of comprehensive income",
    "consolidated statement",
]


@dataclass
class Candidate:
    key: str
    label: str
    value_current: float | None
    value_prior: float | None
    page: int
    line: str
    score: float


def normalise_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.lower().replace("\u2019", "'")).strip()


def parse_number(token: str) -> float | None:
    raw = token.strip()
    if not raw or re.fullmatch(r"\d{4}", raw):
        return None
    multiplier = 1.0
    if raw.endswith("%"):
        multiplier = 0.01
        raw = raw[:-1]
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()")
    raw = raw.replace(",", "").replace(" ", "")
    raw = raw.replace("$", "").replace("RM", "").replace("US", "")
    if raw in {"-", "", "."}:
        return None
    try:
        number = float(raw) * multiplier
    except ValueError:
        return None
    if negative:
        number = -number
    return number


NUMBER_RE = re.compile(r"\(?[-+]?\$?(?:RM|US)?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?\)?")


def extract_numbers(line: str) -> list[float]:
    values: list[float] = []
    for match in NUMBER_RE.findall(line):
        parsed = parse_number(match)
        if parsed is not None:
            values.append(parsed)
    return values


def page_context_score(text: str) -> float:
    lower = normalise_text(text[:2500])
    return 12.0 if any(hint in lower for hint in STATEMENT_HINTS) else 0.0


def candidate_score(line: str, label: str, page_text: str) -> float:
    lower = normalise_text(line)
    score = page_context_score(page_text)
    if lower.startswith(label):
        score += 30
    if f" {label} " in f" {lower} ":
        score += 18
    if "total" in label:
        score += 10
    if any(term in lower for term in ["note", "notes to", "per share", "dividend", "segment"]):
        score -= 8
    if len(lower) > 160:
        score -= 6
    return score


def find_candidates(pages: list[str]) -> tuple[dict[str, Candidate], list[Candidate]]:
    best: dict[str, Candidate] = {}
    debt_components: list[Candidate] = []

    for page_index, page_text in enumerate(pages, start=1):
        lines = [line.strip() for line in page_text.splitlines() if line.strip()]
        for line in lines:
            lower = normalise_text(line)
            values = extract_numbers(line)
            values = [value for value in values if not (1900 <= abs(value) <= 2100 and float(value).is_integer())]
            if not values:
                continue
            for key, labels in LABELS.items():
                for label in labels:
                    if label in lower:
                        cand = Candidate(
                            key=key,
                            label=label,
                            value_current=values[0],
                            value_prior=values[1] if len(values) > 1 else None,
                            page=page_index,
                            line=line[:260],
                            score=candidate_score(line, label, page_text),
                        )
                        if key not in best or cand.score > best[key].score:
                            best[key] = cand
                        break
            for label in DEBT_COMPONENT_LABELS:
                if label in lower:
                    debt_components.append(
                        Candidate(
                            key="debt_component",
                            label=label,
                            value_current=values[0],
                            value_prior=values[1] if len(values) > 1 else None,
                            page=page_index,
                            line=line[:260],
                            score=candidate_score(line, label, page_text),
                        )
                    )
                    break

    if "total_debt" not in best and debt_components:
        selected: dict[str, Candidate] = {}
        for cand in sorted(debt_components, key=lambda c: c.score, reverse=True):
            family = re.sub(r"^(current|non-current|non current|short-term|short term|long-term|long term)\s+", "", cand.label)
            side = "current" if any(x in cand.label for x in ["current", "short"]) and "non" not in cand.label and "long" not in cand.label else "non_current"
            selected.setdefault(f"{side}:{family}", cand)
        picked = list(selected.values())[:6]
        current = sum(c.value_current or 0 for c in picked)
        prior_values = [c.value_prior for c in picked if c.value_prior is not None]
        best["total_debt"] = Candidate(
            key="total_debt",
            label="summed debt components",
            value_current=current,
            value_prior=sum(prior_values) if prior_values else None,
            page=min(c.page for c in picked),
            line="; ".join(c.line for c in picked)[:260],
            score=max(c.score for c in picked) - 5,
        )

    return best, debt_components


def safe_divide(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    result = numerator / denominator
    if math.isfinite(result):
        return result
    return None


def average(current: float | None, prior: float | None) -> float | None:
    if current is None:
        return None
    if prior is None:
        return current
    return (current + prior) / 2


def calc_ratios(values: dict[str, dict[str, float | None]]) -> dict[str, float | None]:
    revenue = values["revenue"]["current"]
    net_income = values["net_income"]["current"]
    total_assets = values["total_assets"]["current"]
    prior_assets = values["total_assets"]["prior"]
    total_equity = values["total_equity"]["current"]
    prior_equity = values["total_equity"]["prior"]
    total_debt = values["total_debt"]["current"]

    avg_assets = average(total_assets, prior_assets)
    avg_equity = average(total_equity, prior_equity)
    npm = safe_divide(net_income, revenue)
    turnover = safe_divide(revenue, avg_assets)
    multiplier = safe_divide(avg_assets, avg_equity)

    return {
        "debtToEquity": safe_divide(total_debt, total_equity),
        "totalDebtRatio": safe_divide(total_debt, total_assets),
        "roe": safe_divide(net_income, avg_equity),
        "roa": safe_divide(net_income, avg_assets),
        "netProfitMargin": npm,
        "totalAssetsTurnover": turnover,
        "equityMultiplier": multiplier,
        "dupontRoe": None if None in (npm, turnover, multiplier) else npm * turnover * multiplier,
    }


def analyse_pdf(path: Path, original_name: str) -> dict[str, Any]:
    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text(x_tolerance=1, y_tolerance=3) or ""
            pages.append(text)

    best, _ = find_candidates(pages)
    values: dict[str, dict[str, float | None]] = {}
    sources: dict[str, Any] = {}
    for key in LABELS:
        cand = best.get(key)
        values[key] = {
            "current": cand.value_current if cand else None,
            "prior": cand.value_prior if cand else None,
        }
        sources[key] = None if not cand else {
            "label": cand.label,
            "page": cand.page,
            "line": cand.line,
            "confidence": max(0, min(100, round(cand.score * 2))),
        }

    missing = [key for key, value in values.items() if value["current"] is None]
    return {
        "id": str(uuid.uuid4()),
        "fileName": original_name,
        "pages": len(pages),
        "values": values,
        "sources": sources,
        "ratios": calc_ratios(values),
        "warnings": [f"Missing {key.replace('_', ' ')}" for key in missing],
    }


def parse_multipart(body: bytes, content_type: str) -> list[tuple[str, bytes]]:
    message = BytesParser(policy=default).parsebytes(
        b"Content-Type: " + content_type.encode("utf-8") + b"\r\n\r\n" + body
    )
    files: list[tuple[str, bytes]] = []
    for part in message.iter_parts():
        filename = part.get_filename()
        if not filename:
            continue
        payload = part.get_payload(decode=True) or b""
        files.append((Path(filename).name, payload))
    return files


class Handler(SimpleHTTPRequestHandler):
    server_version = "FinanceRatioApp/1.0"

    def translate_path(self, path: str) -> str:
        if path == "/" or path.startswith("/static/"):
            relative = "index.html" if path == "/" else path.lstrip("/")
            return str(STATIC_DIR / relative.replace("static/", "", 1))
        return str(STATIC_DIR / "index.html")

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self) -> None:
        if self.path != "/api/analyze":
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > MAX_UPLOAD_BYTES:
                self._json({"error": "Upload is too large."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            content_type = self.headers.get("Content-Type", "")
            body = self.rfile.read(length)
            files = parse_multipart(body, content_type)
            if not files:
                self._json({"error": "No PDF files were received."}, HTTPStatus.BAD_REQUEST)
                return
            if len(files) > MAX_UPLOAD_FILES:
                self._json(
                    {"error": f"Please upload no more than {MAX_UPLOAD_FILES} PDFs at once."},
                    HTTPStatus.BAD_REQUEST,
                )
                return

            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            results: list[dict[str, Any]] = []
            errors: list[dict[str, str]] = []
            for filename, payload in files:
                if not filename.lower().endswith(".pdf"):
                    errors.append({"fileName": filename, "error": "Skipped because it is not a PDF."})
                    continue
                saved = UPLOAD_DIR / f"{uuid.uuid4()}.pdf"
                saved.write_bytes(payload)
                try:
                    results.append(analyse_pdf(saved, filename))
                except Exception as exc:
                    errors.append({"fileName": filename, "error": str(exc)})
                finally:
                    try:
                        saved.unlink()
                    except OSError:
                        pass

            self._json({"results": results, "errors": errors})
        except Exception as exc:
            self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_GET(self) -> None:
        if self.path == "/api/health":
            self._json({"ok": True})
            return
        return super().do_GET()

    def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def main() -> None:
    os.chdir(STATIC_DIR)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    display_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Annual Report Ratio Calculator is running at http://{display_host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
