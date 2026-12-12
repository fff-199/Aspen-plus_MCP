"""Local Clean-Room indexers for user-licensed Aspen Plus Engine\\Dat\\*.xml schemas and Help FTS5 corpora."""
from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
from typing import Any
import xml.etree.ElementTree as ET

from ..config import AspenAutoConfig, get_config


class _CleanHTMLTextExtractor(HTMLParser):
    """Stdlib HTML-to-plain-text extractor (no external BeautifulSoup dependency required)."""

    _SKIP_TAGS = {"script", "style", "noscript", "svg"}
    _BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "dt", "dd"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif t == "title" and self._skip_depth == 0:
            self._in_title = True
        elif t in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t == "title":
            self._in_title = False
        elif t in self._BLOCK_TAGS and self._skip_depth == 0:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)

    def result(self) -> tuple[str, str]:
        title = re.sub(r"\s+", " ", "".join(self.title_parts)).strip()
        raw = "".join(self.text_parts)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        body = "\n".join(ln for ln in lines if ln)
        return title, body


def _find_7z_executable(override: str | Path | None = None) -> Path | None:
    if override:
        p = Path(override)
        return p if p.exists() else None
    found = shutil.which("7z") or shutil.which("7za")
    if found:
        return Path(found)
    for cand in (
        Path(r"C:\Program Files\7-Zip\7z.exe"),
        Path(r"C:\Program Files (x86)\7-Zip\7z.exe"),
    ):
        if cand.exists():
            return cand
    return None


def _extract_pdf_text(pdf_path: Path) -> tuple[int, str]:
    """Extract plain text from a local PDF using optional PyMuPDF (fitz) or pypdf."""
    try:
        import fitz  # type: ignore[import-not-found]

        with fitz.open(pdf_path) as doc:
            pages = [page.get_text("text") for page in doc]
            return len(pages), "\n".join(pages)
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]

        reader = PdfReader(str(pdf_path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return len(pages), "\n".join(pages)
    except Exception:
        return 0, ""


class _HTMLTableExtractor(HTMLParser):
    """Stdlib HTML table extractor for locally parsing Aspen Help Option Codes tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._cur_table: list[list[str]] | None = None
        self._cur_row: list[str] | None = None
        self._cur_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "table":
            self._cur_table = []
        elif t == "tr" and self._cur_table is not None:
            self._cur_row = []
        elif t in ("td", "th") and self._cur_row is not None:
            self._cur_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._cur_cell is not None and self._cur_row is not None:
            cell_txt = re.sub(r"\s+", " ", "".join(self._cur_cell)).strip()
            self._cur_row.append(cell_txt)
            self._cur_cell = None
        elif t == "tr" and self._cur_row is not None and self._cur_table is not None:
            if any(self._cur_row):
                self._cur_table.append(self._cur_row)
            self._cur_row = None
        elif t == "table" and self._cur_table is not None:
            if self._cur_table:
                self.tables.append(self._cur_table)
            self._cur_table = None

    def handle_data(self, data: str) -> None:
        if self._cur_cell is not None:
            self._cur_cell.append(data)


_KOP_MODEL_STOP = {"AND", "FOR", "THE", "ALL", "USE", "NOT", "EOS", "NRTL", "DEFAULT", "MODEL", "OPTION", "CODE", "MODELS", "CODES"}


def _extract_kop_model_tokens(text: str) -> list[str]:
    toks = re.findall(r"\b([A-Z][A-Z0-9-]{2,15})\b", text)
    return [t for t in toks if t not in _KOP_MODEL_STOP and not t.isdigit()]


def _extract_kops_from_help_html(html_path: Path, model_slots: dict[str, dict[str, list[dict[str, str]]]]) -> int:
    """Parse Option Codes tables from a locally extracted Aspen Help ref2 HTML page."""
    raw = html_path.read_text(encoding="utf-8", errors="ignore")
    title, body = _parse_html_file(html_path)
    added = 0
    fname = html_path.name

    # Special prose format (e.g. GMENRTL)
    if "gmenrtl" in fname.lower():
        for m in re.finditer(r"Option code\s+(\d+)\.?\s+([^\n]+)", body, re.I):
            slot, desc = m.group(1), m.group(2).strip()
            model_slots.setdefault("GMENRTL", {}).setdefault(f"KOP({slot})", []).append(
                {"value": "prose", "description": desc, "source": fname}
            )
            added += 1

    ext = _HTMLTableExtractor()
    ext.feed(raw)
    title_models = _extract_kop_model_tokens(title)

    for tbl in ext.tables:
        current_models: list[str] = list(title_models)
        current_slot = ""
        for row in tbl:
            if len(row) < 3:
                continue
            r0_low = row[0].lower()
            if r0_low.startswith("model") or r0_low.startswith("option code"):
                continue
            if len(row) >= 4:
                c0, c1, c2, c3 = row[0], row[1], row[2], " | ".join(row[3:]).strip()
                toks0 = _extract_kop_model_tokens(c0)
                if toks0:
                    current_models = toks0
                if c1.isdigit():
                    current_slot = c1
                if toks0 and not c1 and not c2 and not c3:
                    continue
                if current_models and current_slot and re.match(r"^-?\d+$", c2):
                    for mod in current_models:
                        model_slots.setdefault(mod, {}).setdefault(f"KOP({current_slot})", []).append(
                            {"value": c2, "description": c3, "source": fname}
                        )
                        added += 1
                elif current_models and c1.isdigit() and c3:
                    model_slots.setdefault(current_models[0], {}).setdefault(f"KOP({c1})", []).append(
                        {"value": c2 or "header", "description": c3, "source": fname}
                    )
                    added += 1
            elif len(row) == 3 and current_models:
                c0, c1, c2 = row[0], row[1], row[2]
                if c0.isdigit():
                    current_slot = c0
                if current_slot and re.match(r"^-?\d+$", c1):
                    for mod in current_models:
                        model_slots.setdefault(mod, {}).setdefault(f"KOP({current_slot})", []).append(
                            {"value": c1, "description": c2, "source": fname}
                        )
                        added += 1
    return added


def _infer_help_subsystem(label: str, rel_parts: tuple[str, ...]) -> tuple[str | None, str]:
    """Infer Aspen Help subsystem from MadCap Flare / CHM relative paths; return (None, ...) to skip UI skins."""
    low_parts = [p.lower() for p in rel_parts]
    # Skip MadCap Flare skin/navigation/data chrome files
    if any(seg in ("skin", "skins", "data", "resources", "csh", "whdata", "whgdata", "whxdata") for seg in low_parts[:-1]):
        return None, ""
    # MadCap Flare layout: Subsystems/<subsystem>/Content/.../<file>.htm
    for idx, seg in enumerate(low_parts[:-1]):
        if seg == "subsystems" and idx + 1 < len(rel_parts) - 1:
            subsys = rel_parts[idx + 1].lower()
            rest = "/".join(rel_parts[idx + 2 :])
            return subsys, rest
    # Root Content folder inside APlusHtmlHelp.exe
    if "content" in low_parts[:-1]:
        c_idx = low_parts.index("content")
        after = rel_parts[c_idx + 1 : -1]
        subsys = after[0].lower() if (after and after[0].lower() not in ("html", "resources")) else (
            "_root" if label == "aplus" else label
        )
        return subsys, "/".join(rel_parts[c_idx + 1 :])
    # Custom/flat directory layout (e.g., tests or CHM extracted)
    for seg in rel_parts[:-1]:
        if seg.lower() not in ("html", "webhelp", "aplus", "resources", "aplushtmlhelp", "apedhtmlhelp"):
            return seg.lower(), "/".join(rel_parts)
    return label.lower(), "/".join(rel_parts)


def _parse_html_file(html_path: Path) -> tuple[str, str]:
    raw_bytes = html_path.read_bytes()
    head = raw_bytes[:1024].decode("ascii", errors="ignore")
    m = re.search(r"charset=([A-Za-z0-9_-]+)", head, re.I)
    enc = m.group(1).lower() if m else "utf-8"
    if enc in ("windows-1252", "cp1252", "iso-8859-1", "latin-1"):
        raw = raw_bytes.decode("cp1252", errors="replace")
    else:
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raw = raw_bytes.decode("cp1252", errors="replace")
    parser = _CleanHTMLTextExtractor()
    parser.feed(raw)
    title, body = parser.result()
    return title or html_path.stem, body


def build_local_help_index(
    config: AspenAutoConfig | None = None,
    *,
    aspen_plus_root: str | Path | None = None,
    html_dirs: list[str | Path] | None = None,
    help_files: list[str | Path] | None = None,
    examples_dir: str | Path | None = None,
    output_db_path: str | Path | None = None,
    seven_zip_path: str | Path | None = None,
    include_examples_pdf: bool = True,
) -> dict[str, Any]:
    """Build a local SQLite FTS5 Help database from the user's own licensed Aspen Plus installation.

    Zero proprietary help content is bundled with aspen-auto. Each user runs `aspen-cli init-help`
    locally against their own licensed Aspen installation (or custom HTML/help directories for testing).
    """
    cfg = config or get_config()
    root = Path(aspen_plus_root) if aspen_plus_root else cfg.aspen_plus_root
    out_db = Path(output_db_path) if output_db_path else (cfg.local_cache_dir / "aspen_help.db")
    out_db.parent.mkdir(parents=True, exist_ok=True)

    discovered_html_dirs: list[tuple[str, Path]] = []
    discovered_help_files: list[Path] = []
    warnings: list[str] = []

    for idx, hd in enumerate(html_dirs or []):
        p = Path(hd)
        if p.exists() and p.is_dir():
            discovered_html_dirs.append((p.name or f"custom_{idx}", p))

    for hf in help_files or []:
        p = Path(hf)
        if p.exists() and p.is_file():
            discovered_help_files.append(p)

    # Auto-discover standard help archives & plain-text CLI help from local Aspen installation
    archives: list[tuple[str, Path]] = []
    if root is not None and root.exists():
        ap_help_exe = root / "GUI" / "Xeq" / "APlusHtmlHelp.exe"
        if ap_help_exe.exists():
            archives.append(("aplus", ap_help_exe))
        for cli_name in ("aspen.help", "iap.hlp", "strlib.hlp"):
            cand = root / "Engine" / "Xeq" / cli_name
            if cand.exists() and cand not in discovered_help_files:
                discovered_help_files.append(cand)
        # Sibling AprSystem / Aspen Properties directories (same install parent, zero hardcoded drive letters)
        parent = root.parent
        ver_suffix = cfg.aspen_version
        for sib_pat, rel, label in (
            (f"AprSystem V{ver_suffix}", Path("PropertiesDatabase") / "Bin" / "APEDHtmlHelp.exe", "aped"),
            (f"AprSystem V{ver_suffix}", Path("GUI") / "Xeq" / "aspenoli.chm", "aspenoli"),
        ):
            cand = parent / sib_pat / rel
            if cand.exists():
                archives.append((label, cand))
        prop_help = parent / f"Aspen Properties V{ver_suffix}" / "Engine" / "Xeq" / "aspenprop.help"
        if prop_help.exists() and prop_help not in discovered_help_files:
            discovered_help_files.append(prop_help)

    ex_dir = Path(examples_dir) if examples_dir else (root / "GUI" / "Examples" if root is not None else None)

    if not discovered_html_dirs and not discovered_help_files and not archives and not (ex_dir and ex_dir.exists()):
        raise FileNotFoundError(
            "No local Aspen Plus Help sources found. Install Aspen Plus locally, set ASPEN_PLUS_ROOT, "
            "or pass --html-dir / --help-file."
        )

    seven_zip = _find_7z_executable(seven_zip_path)
    tmp_ctx = tempfile.TemporaryDirectory(prefix="aspen_help_extract_")
    try:
        if archives:
            if seven_zip is None:
                warnings.append(
                    f"Found {len(archives)} compressed help archive(s) ({[a[0] for a in archives]}), "
                    "but 7z executable was not found on PATH or standard 7-Zip folder; skipped archive extraction."
                )
            else:
                for label, arc_path in archives:
                    dest = Path(tmp_ctx.name) / label
                    dest.mkdir(parents=True, exist_ok=True)
                    proc = subprocess.run(
                        [str(seven_zip), "x", "-y", f"-o{dest}", str(arc_path)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if proc.returncode == 0:
                        discovered_html_dirs.append((label, dest))
                    else:
                        warnings.append(f"7z extraction failed for {arc_path.name} (exit {proc.returncode}).")

        tmp_db = out_db.with_suffix(".db.tmp")
        if tmp_db.exists():
            tmp_db.unlink()

        conn = sqlite3.connect(tmp_db)
        try:
            conn.executescript(
                """
                CREATE TABLE topics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    subsystem TEXT NOT NULL,
                    title TEXT NOT NULL,
                    md_path TEXT NOT NULL UNIQUE,
                    source_file TEXT NOT NULL,
                    body_text TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE topics_fts USING fts5(
                    subsystem, title, md_path, source_file, body_text,
                    content='topics', content_rowid='id'
                );
                CREATE TABLE examples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pdf_name TEXT NOT NULL,
                    pdf_path TEXT NOT NULL UNIQUE,
                    page_count INTEGER NOT NULL DEFAULT 0,
                    body_text TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE examples_fts USING fts5(
                    pdf_name, pdf_path, body_text,
                    content='examples', content_rowid='id'
                );
                """
            )

            topics_indexed = 0
            subsystems: Counter[str] = Counter()
            seen_paths: set[str] = set()

            def _insert_topic(subsys: str, title: str, md_path: str, src: str, body: str) -> None:
                nonlocal topics_indexed
                if not body.strip() or md_path in seen_paths:
                    return
                seen_paths.add(md_path)
                cur = conn.execute(
                    "INSERT INTO topics (subsystem, title, md_path, source_file, body_text) VALUES (?, ?, ?, ?, ?)",
                    (subsys, title, md_path, src, body),
                )
                conn.execute(
                    "INSERT INTO topics_fts (rowid, subsystem, title, md_path, source_file, body_text) VALUES (?, ?, ?, ?, ?, ?)",
                    (cur.lastrowid, subsys, title, md_path, src, body),
                )
                topics_indexed += 1
                subsystems[subsys] += 1

            # 1. Index HTML/HTM topics + extract local KOP Option Codes tables from ref2
            kop_models: dict[str, dict[str, list[dict[str, str]]]] = {}
            for label, hdir in discovered_html_dirs:
                for hp in sorted(hdir.rglob("*.htm*")):
                    if hp.suffix.lower() not in (".htm", ".html"):
                        continue
                    try:
                        rel_parts = hp.relative_to(hdir).parts
                        rel = hp.relative_to(hdir).as_posix()
                    except ValueError:
                        rel_parts = (hp.name,)
                        rel = hp.name
                    subsys, sub_rel = _infer_help_subsystem(label, rel_parts)
                    if subsys is None:
                        continue
                    try:
                        title, body = _parse_html_file(hp)
                    except Exception:
                        continue
                    md_key = f"{subsys}/{hp.stem}.md" if f"{subsys}/{hp.stem}.md" not in seen_paths else f"{subsys}/{sub_rel}"
                    _insert_topic(subsys, title, md_key, rel, body)
                    if "option" in hp.name.lower() and "code" in hp.name.lower():
                        try:
                            _extract_kops_from_help_html(hp, kop_models)
                        except Exception:
                            pass

            # Persist locally decoded KOP option-code dictionary if any models were extracted
            kop_out_path: str | None = None
            if kop_models:
                kop_p = cfg.local_kop_index_path
                kop_p.parent.mkdir(parents=True, exist_ok=True)
                kop_p.write_text(
                    json.dumps(
                        {"models_count": len(kop_models), "models": dict(sorted(kop_models.items()))},
                        indent=2,
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                kop_out_path = str(kop_p)

            # 2. Index plain-text CLI help files
            for hf in discovered_help_files:
                try:
                    txt = hf.read_text(encoding="latin-1", errors="ignore").strip()
                except Exception:
                    continue
                _insert_topic("engine_cli", hf.name, f"engine_cli/{hf.stem}.md", hf.name, txt)

            # 3. Optionally index local official example PDFs (if PyMuPDF or pypdf is available)
            examples_indexed = 0
            if include_examples_pdf and ex_dir is not None and ex_dir.exists():
                pdfs = sorted(ex_dir.rglob("*.pdf"))
                if pdfs:
                    for pdf in pdfs:
                        pages, body = _extract_pdf_text(pdf)
                        if not body.strip():
                            continue
                        try:
                            rel_pdf = pdf.relative_to(ex_dir).as_posix()
                        except ValueError:
                            rel_pdf = pdf.name
                        cur = conn.execute(
                            "INSERT OR IGNORE INTO examples (pdf_name, pdf_path, page_count, body_text) VALUES (?, ?, ?, ?)",
                            (pdf.name, rel_pdf, pages, body),
                        )
                        if cur.lastrowid:
                            conn.execute(
                                "INSERT INTO examples_fts (rowid, pdf_name, pdf_path, body_text) VALUES (?, ?, ?, ?)",
                                (cur.lastrowid, pdf.name, rel_pdf, body),
                            )
                            examples_indexed += 1
                    if examples_indexed == 0:
                        warnings.append(
                            f"Found {len(pdfs)} example PDF(s) under {ex_dir}, but neither PyMuPDF (`fitz`) nor `pypdf` is installed."
                        )

            conn.commit()
        finally:
            conn.close()

        shutil.move(str(tmp_db), str(out_db))
        return {
            "indexed": True,
            "output_db_path": str(out_db),
            "topics_indexed": topics_indexed,
            "subsystems_count": len(subsystems),
            "top_subsystems": dict(subsystems.most_common(12)),
            "examples_indexed": examples_indexed,
            "kop_models_indexed": len(kop_models),
            "kop_output_path": kop_out_path,
            "warnings": warnings,
        }
    finally:
        tmp_ctx.cleanup()


def build_local_schema_index(
    config: AspenAutoConfig | None = None,
    *,
    engine_dat_dir: str | Path | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Scan the user's own local Aspen Plus Engine\\Dat\\*.xml files to generate a local variable dictionary.

    No proprietary Aspen files are bundled with this repository; each user generates their own index locally.
    """
    cfg = config or get_config()
    dat_dir = Path(engine_dat_dir) if engine_dat_dir else cfg.engine_dat_dir
    if dat_dir is None or not dat_dir.exists():
        raise FileNotFoundError(
            "Aspen Plus Engine\\Dat directory not found. Install Aspen Plus locally or set ASPEN_PLUS_ROOT."
        )

    blocks: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    total_vars = 0

    for xml_path in sorted(dat_dir.glob("*.xml")):
        try:
            root = ET.parse(xml_path).getroot()
        except Exception:
            continue

        feats: list[dict[str, str]] = []
        type_counts: Counter[str] = Counter()
        seen: set[str] = set()
        for el in root.iter():
            name = el.attrib.get("name") or el.attrib.get("Name") or el.attrib.get("id")
            ftype = el.attrib.get("type") or el.attrib.get("Type") or el.tag
            if name and name not in seen and name.isascii() and len(name) <= 40:
                if name.isupper() or "_" in name:
                    seen.add(name)
                    feats.append({"name": name, "type": str(ftype)})
                    type_counts[str(ftype)] += 1

        if not feats:
            continue
        total_vars += len(feats)
        entry = {
            "target": xml_path.stem,
            "n_features": len(feats),
            "types": dict(type_counts),
            "features": feats,
        }
        if xml_path.stem.lower().startswith("block"):
            blocks.append(entry)
        else:
            others.append(entry)

    out_p = Path(output_path) if output_path else cfg.local_schema_index_path
    out_p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"blocks": blocks, "others": others}
    out_p.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "indexed": True,
        "engine_dat_dir": str(dat_dir),
        "output_path": str(out_p),
        "block_files": len(blocks),
        "other_files": len(others),
        "total_variables": total_vars,
    }
