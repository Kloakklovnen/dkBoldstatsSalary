#!/usr/bin/env python3
"""
Extract income-statement and employee figures from Danish football
clubs' XBRL annual report filings (xbrl/<club>/*) into one
consolidated, tidy CSV (output/income_statement.csv).

Handles two on-disk shapes found under xbrl/<club>/:
  1. Plain XBRL instance documents (*.xml) - including the "flattened"
     instance documents that Erhvervsstyrelsen also provides for IFRS
     filers, which are structurally identical to a plain XBRL instance
     even though they declare ix:/xhtml namespaces they don't use.
  2. Inline XBRL reports (*.xhtml, or *.xhtml packed inside *.zip
     together with the filer's own extension taxonomy) - used as a
     fallback for facts that are only tagged inside the full report
     (e.g. some employee-count facts on IFRS filers use ix:'s
     target="DKGAAP" mechanism and are dropped from the flattened xml).

Re-running this script is safe: it re-scans everything under xbrl/
and overwrites output/income_statement.csv, plus the Kimball star
schema CSVs (output/dim_club.csv, dim_time.csv, dim_account.csv,
fact_financials.csv) - a client-side mirror of what ddl/*.sql's
build_kimball_star() builds inside the database, using the exact same
surrogate-key assignment so the two always agree.
"""
import csv
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

from lxml import etree

from taxonomy_map import CONCEPT_MAP, CANONICAL_META, CANONICAL_ORDER, CLUB_DISPLAY_NAMES, ALWAYS_POSITIVE_CODES

ROOT = Path(__file__).resolve().parent
XBRL_DIR = ROOT / "xbrl"
OUTPUT_DIR = ROOT / "output"

XBRLI_NS = "http://www.xbrl.org/2003/instance"

# No club in this dataset (down to the smallest 3rd-division sides) has
# anywhere near this many average employees - a confirmed guard against
# a real source-data tagging error, not a plausible real headcount.
AVG_EMPLOYEES_SANITY_CEILING = 3000


def local_name(tag):
    if not isinstance(tag, str):
        return ""
    return etree.QName(tag).localname if "{" in tag else tag


def mark_primary_period(contexts):
    """Flags, in place, whichever context(s) share the latest end date
    in this file as that file's own "current"/headline period, as
    opposed to a comparative/historical column.

    This used to be done by comparing the context's end-year to a year
    guessed from the filename - which fails outright for some real
    filenames (Lyngby's FY2023 filing is named "offentliggorelse303.xml",
    with no parseable year at all) and can't distinguish a file's real
    headline period from a same-calendar-year comparative column (seen
    for clubs that filed a short stub period around a fiscal-year
    change: the stub period and the adjacent full-year comparative can
    both end in the same calendar year). Comparing end dates within the
    file itself has neither problem and needs no filename parsing.
    """
    end_dates = [c["end"] for c in contexts.values() if c.get("end")]
    max_end = max(end_dates) if end_dates else None
    for c in contexts.values():
        c["is_primary_period"] = bool(max_end) and c.get("end") == max_end


def qname_local(text):
    """Local part of a prefixed QName string like 'ifrs-full:SeparateMember'."""
    return (text or "").strip().split(":")[-1]


def parse_contexts(root):
    """id -> dict(cvr, start, end, scope) for every usable xbrli:context.

    scope is 'consolidated' (the whole-entity/default figure - the
    normal case) or 'parent_only' (explicitly tagged via IFRS's
    ConsolidatedAndSeparateFinancialStatementsAxis / SeparateMember -
    some filers, e.g. Brøndby for FY2021-2023, only tag their income
    statement this way, with no consolidated figure anywhere in the
    filing at all). Any OTHER dimensional context (business segment,
    asset class, auditor/board-member identification, ...) is not a
    usable top-line fact either way and is dropped entirely, same as
    before.
    """
    contexts = {}
    for ctx in root.iter():
        if local_name(ctx.tag) != "context":
            continue
        cid = ctx.get("id")
        cvr = other_id = None
        start = end = None
        scope = "consolidated"
        unusable = False
        for el in ctx.iter():
            ln = local_name(el.tag)
            if ln == "explicitMember":
                axis = qname_local(el.get("dimension"))
                member = qname_local(el.text)
                # Two different taxonomies tag the same consolidated-vs-
                # parent-only split: IFRS's ConsolidatedAndSeparateFinancial
                # StatementsAxis (only ever seen with an explicit
                # SeparateMember - the consolidated figure is the implicit
                # default, untagged) and Danish GAAP's cmn:ConsolidatedSolo
                # Dimension (seen tagged explicitly for both members).
                if axis == "ConsolidatedAndSeparateFinancialStatementsAxis" and member == "SeparateMember":
                    scope = "parent_only"
                elif axis == "ConsolidatedSoloDimension" and member == "ConsolidatedMember":
                    scope = "consolidated"
                elif axis == "ConsolidatedSoloDimension" and member in ("SoloMember", "ParentMember"):
                    scope = "parent_only"
                else:
                    unusable = True
            elif ln == "typedMember":
                unusable = True
            if ln == "identifier":
                # Some IFRS/ESEF filings identify the entity by LEI
                # instead of CVR. Periods are keyed on (start, end) only
                # (not the identifier), so this never splits one fiscal
                # period into two; CVR is just preferred for display.
                scheme = (el.get("scheme") or "").lower()
                text = (el.text or "").strip() or None
                if "cvr" in scheme:
                    cvr = text
                else:
                    other_id = text
            elif ln == "startDate":
                start = (el.text or "").strip() or None
            elif ln == "endDate":
                end = (el.text or "").strip() or None
            elif ln == "instant":
                end = (el.text or "").strip() or None
        if cid and not unusable:
            contexts[cid] = {"cvr": cvr, "other_id": other_id, "start": start, "end": end, "scope": scope}
    return contexts


def parse_units(root):
    """id -> currency-or-unit-code string, best effort."""
    units = {}
    for unit in root.iter():
        if local_name(unit.tag) != "unit":
            continue
        uid = unit.get("id")
        measure = None
        for el in unit.iter():
            if local_name(el.tag) == "measure":
                measure = (el.text or "").strip()
                break
        if uid:
            units[uid] = (measure or "").split(":")[-1] or None
    return units


NUMBER_CLEAN_RE = re.compile(r"[^\d,.\-]")


def parse_ix_number(el):
    """Decode an ix:nonFraction element's numeric value (format/scale/sign)."""
    raw = "".join(el.itertext()).strip()
    if not raw or raw in ("-", "–"):
        return None
    # Human-readable accounting negative notations - "(4.148)" or a
    # trailing "4.148-" - rather than a leading minus sign. Not seen in
    # any current filing (inline XBRL has the dedicated sign="-"
    # attribute for this instead), but NUMBER_CLEAN_RE below would
    # otherwise either silently drop the parens (turning this into a
    # wrong-but-plausible-looking *positive* value - worse than being
    # dropped) or leave a trailing "-" that fails float() outright.
    sign_flip = False
    if raw.startswith("(") and raw.endswith(")"):
        sign_flip = True
        raw = raw[1:-1].strip()
    elif raw.endswith("-"):
        sign_flip = True
        raw = raw[:-1].strip()
    raw = NUMBER_CLEAN_RE.sub("", raw)
    fmt = (el.get("format") or "").lower()
    if "commadot" in fmt or "dot-decimal" in fmt:
        # US-style: comma = thousands separator, dot = decimal separator.
        raw = raw.replace(",", "")
    elif "dotcomma" in fmt or "comma-decimal" in fmt or "eu-" in fmt:
        # EU-style: dot = thousands separator, comma = decimal separator.
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    if not raw or raw == "-":
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    scale = el.get("scale")
    if scale:
        try:
            value *= 10 ** int(scale)
        except ValueError:
            pass
    if sign_flip:
        value = -value
    if el.get("sign") == "-":
        value = -value
    return value


def extract_facts_plain(xml_path):
    """Facts from a plain/flattened XBRL instance: elements with a
    contextRef attribute, matched by local element name."""
    parser = etree.XMLParser(recover=True, huge_tree=True)
    try:
        tree = etree.parse(str(xml_path), parser)
    except etree.XMLSyntaxError as e:
        print(f"  ! could not parse {xml_path}: {e}", file=sys.stderr)
        return []
    root = tree.getroot()
    contexts = parse_contexts(root)
    mark_primary_period(contexts)
    units = parse_units(root)

    facts = []
    for el in root.iter():
        ctx_ref = el.get("contextRef")
        if not ctx_ref:
            continue
        code = CONCEPT_MAP.get(local_name(el.tag))
        if not code:
            continue
        ctx = contexts.get(ctx_ref)
        if not ctx or not ctx.get("end"):
            continue
        text = (el.text or "").strip()
        if not text:
            continue
        try:
            value = float(text)
        except ValueError:
            continue
        unit = units.get(el.get("unitRef"))
        facts.append((ctx, code, value, unit))
    return facts


def extract_facts_inline(xhtml_bytes, source_name):
    """Facts from an inline-XBRL (X)HTML report: ix:nonFraction/nonNumeric
    elements, resolved by local element name via the 'name' QName."""
    parser = etree.XMLParser(recover=True, huge_tree=True)
    try:
        root = etree.fromstring(xhtml_bytes, parser)
    except etree.XMLSyntaxError as e:
        print(f"  ! could not parse {source_name}: {e}", file=sys.stderr)
        return []
    if root is None:
        return []

    contexts = parse_contexts(root)
    mark_primary_period(contexts)
    units = parse_units(root)

    facts = []
    for el in root.iter():
        ln = local_name(el.tag)
        if ln != "nonFraction":
            continue
        name_attr = el.get("name")
        ctx_ref = el.get("contextRef")
        if not name_attr or not ctx_ref:
            continue
        concept_local = name_attr.split(":")[-1]
        code = CONCEPT_MAP.get(concept_local)
        if not code:
            continue
        ctx = contexts.get(ctx_ref)
        if not ctx or not ctx.get("end"):
            continue
        value = parse_ix_number(el)
        if value is None:
            continue
        unit = units.get(el.get("unitRef"))
        facts.append((ctx, code, value, unit))
    return facts


def year_of(date_str):
    return int(date_str[:4]) if date_str else None


def collect_club_facts(club_dir):
    """Merge facts from every file in a club's folder into
    {(period_start, period_end): {code: (value, unit, scope, is_primary,
    source_file)}}, preferring a file's own reporting year over figures
    picked up as comparatives/history from another year's filing."""
    periods = {}  # (start, end) -> {code: (value, unit, scope, is_primary, source_file)}

    xml_files = sorted(club_dir.glob("*.xml"))
    xhtml_files = sorted(club_dir.glob("*.xhtml"))
    zip_files = sorted(club_dir.glob("*.zip"))

    # Plain .xml/.xhtml files are parsed first and are cheap/reliable, but
    # some facts (e.g. employee counts on IFRS filers, tagged with ix's
    # target="DKGAAP") only appear in the full inline report inside the
    # zip, so zips are always parsed too, purely to fill in gaps left by
    # the other sources (see the is_primary merge logic below).
    jobs = []  # (source_label, facts_fn)
    for f in xml_files:
        jobs.append((f.name, lambda f=f: extract_facts_plain(f)))
    for f in xhtml_files:
        jobs.append((f.name, lambda f=f: extract_facts_inline(f.read_bytes(), f.name)))
    for f in zip_files:
        try:
            with zipfile.ZipFile(f) as zf:
                report_names = [n for n in zf.namelist() if n.endswith((".xhtml", ".html"))]
                if not report_names:
                    continue
                report_name = max(report_names, key=lambda n: zf.getinfo(n).file_size)
                data = zf.read(report_name)
        except zipfile.BadZipFile as e:
            print(f"  ! bad zip {f}: {e}", file=sys.stderr)
            continue
        jobs.append((f"{f.name}!{report_name}", lambda data=data, n=f"{f.name}!{report_name}": extract_facts_inline(data, n)))

    for label, fn in jobs:
        facts = fn()
        for ctx, code, value, unit in facts:
            key = (ctx["start"], ctx["end"])
            is_primary = ctx.get("is_primary_period", False)
            scope = ctx.get("scope", "consolidated")
            slot = periods.setdefault(key, {})
            # A later filing's "5-year historical highlights" table can
            # retag an older period under a *different* CVR (e.g. after
            # a legal restructuring - FCK's pre-2023 years show up
            # tagged under F.C. København P/S's CVR in a later filing's
            # history table, even though those years were actually filed
            # by PARKEN Sport & Entertainment A/S under its own CVR), so
            # this must not just take whichever file happened to be
            # processed last. Prefer the period's own reporting year,
            # and within that, prefer an actual CVR over an LEI/other id.
            cvr_candidate = ctx.get("cvr") or ctx.get("other_id")
            if cvr_candidate:
                cvr_rank = (is_primary, bool(ctx.get("cvr")))
                if "__cvr__" not in slot or cvr_rank > slot["__cvr_rank__"]:
                    slot["__cvr__"] = cvr_candidate
                    slot["__cvr_rank__"] = cvr_rank
            existing = slot.get(code)
            # Priority: a consolidated figure always wins over a
            # parent_only one (used only as a last resort when no
            # consolidated figure exists anywhere for that period/item -
            # e.g. Brøndby FY2021-2023), and within the same scope, a
            # file's own reporting year wins over a figure picked up as
            # comparative/history from another year's filing.
            new_rank = (scope == "consolidated", is_primary)
            if existing is None or new_rank > (existing[2] == "consolidated", existing[3]):
                slot[code] = (value, unit, scope, is_primary, label)

    return periods


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)
    out_path = OUTPUT_DIR / "income_statement.csv"

    rows = []
    for club_dir in sorted(XBRL_DIR.iterdir()):
        if not club_dir.is_dir():
            continue
        club = club_dir.name
        display = CLUB_DISPLAY_NAMES.get(club, club)
        print(f"Processing {club} ...")
        periods = collect_club_facts(club_dir)
        club_rows = []
        for (start, end), facts in sorted(periods.items(), key=lambda kv: (kv[0][1] or "")):
            cvr = facts.get("__cvr__", "")
            # Some filings pad a 5-year historical table with slots for
            # years before the entity's XBRL history began, carrying
            # stray zero/near-zero placeholder facts rather than a real
            # reported year - drop periods with no real business signal.
            anchor_codes = (
                "revenue", "avg_employees", "staff_costs_total", "profit_loss",
                "total_assets", "total_equity",
            )
            if not any(facts.get(code, (0,))[0] for code in anchor_codes):
                continue
            fiscal_year = year_of(end)
            for code in CANONICAL_ORDER:
                if code not in facts:
                    continue
                value, unit, scope, is_primary, source_file = facts[code]
                if code in ALWAYS_POSITIVE_CODES:
                    value = abs(value)
                if code == "avg_employees" and value > AVG_EMPLOYEES_SANITY_CEILING:
                    # Confirmed source-data error, not a parsing bug:
                    # Vejle's own 2016 filing literally tags
                    # AverageNumberOfEmployees with the same unitRef used
                    # for monetary (DKK) figures elsewhere in that file,
                    # giving "43000" (and "42000" for the comparative)
                    # instead of a plausible headcount. No club in this
                    # dataset has anywhere near 1,000 average employees,
                    # let alone tens of thousands, so rather than guess
                    # at a correction (/1000? some other factor?) this
                    # is dropped - a gap is more honest than a plausible-
                    # looking but unverified "fixed" number.
                    continue
                label_da, label_en, unit_type, category = CANONICAL_META[code]
                club_rows.append({
                    "club": club,
                    "club_display_name": display,
                    "cvr": cvr or "",
                    "fiscal_year": fiscal_year,
                    "period_start": start,
                    "period_end": end,
                    "category": category,
                    "item_code": code,
                    "item_label_da": label_da,
                    "item_label_en": label_en,
                    "unit_type": unit_type,
                    "value": value,
                    "currency_or_unit": unit or "",
                    "consolidation_scope": scope,
                    "source_file": source_file,
                    "_is_primary": is_primary,
                })

        # A fiscal-year change (e.g. FC Roskilde's 18-month transition
        # period) can leave two distinct periods both ending in the same
        # calendar year, each contributing a row for the same item_code -
        # e.g. staff_costs_total appears once from the club's own 18-month
        # filing and again from a later filing's restated "just this
        # calendar year" comparative column. Both values are genuine, but
        # they are NOT additive: keeping both would double it on a plain
        # SUM(value) GROUP BY fiscal_year, which is the only way most
        # consumers of this CSV (Power BI without any extra filter step)
        # ever look at it - so here, not a flag left for the consumer to
        # remember to apply, the non-primary period's row for that
        # item_code is simply dropped per (fiscal_year, item_code): the
        # club's own primary filing wins whenever both periods report the
        # same item_code. A code that only exists in the non-primary
        # period (that same FC Roskilde comparative column is the only
        # place a wages/pension/social-security breakdown for 2015 exists
        # anywhere) is kept regardless, since there's no primary
        # alternative to prefer - only genuine same-year duplicates are
        # dropped, never unique data.
        has_primary_for = set()
        for row in club_rows:
            if row["_is_primary"]:
                has_primary_for.add((row["fiscal_year"], row["item_code"]))
        survivors = []
        for row in club_rows:
            key = (row["fiscal_year"], row["item_code"])
            keep = row["_is_primary"] or key not in has_primary_for
            del row["_is_primary"]
            if keep:
                survivors.append(row)

        # A club that shortened its fiscal year to move onto the
        # calendar year (Lyngby, hb_køge, Vendsyssel: July-June ->
        # calendar year) typically splits the 18-month transition into
        # two separate *primary* filings - a final 12-month July-June
        # year, then a 6-month July-December stub - rather than filing
        # one combined 18-month period the way Brøndby did (see
        # README). Both rows are genuinely each a club's own primary
        # period in its own filing (neither is a comparative), so the
        # drop-the-non-primary-one logic above leaves both - they
        # aren't the duplicate/comparative pair that logic is for.
        # Merging them into one row (summing monetary flow values,
        # widening period_start/period_end to span both) collapses
        # this to the same shape as Brøndby's case: one row, one
        # (18-month-wide, not 12-month) fiscal_year label - instead of
        # two rows that look like unexplained duplicates and that a
        # plain SUM() by fiscal_year would add together anyway.
        groups = {}
        for row in survivors:
            groups.setdefault((row["fiscal_year"], row["item_code"]), []).append(row)
        for group in groups.values():
            if len(group) == 1 or not group[0]["period_start"]:
                rows.extend(group)
                continue
            merged = dict(group[0])
            merged["period_start"] = min(r["period_start"] for r in group)
            merged["period_end"] = max(r["period_end"] for r in group)
            merged["source_file"] = " + ".join(sorted({r["source_file"] for r in group}))
            if merged["unit_type"] == "count":
                # A headcount average isn't additive across sub-periods
                # the way a cost or revenue flow is - summing two
                # average headcounts would overstate it (Lyngby's
                # 58-average 12-month period plus its 49-average
                # 6-month stub isn't "107 average employees" over the
                # combined 18 months). A day-weighted mean of the two
                # already-real sub-period averages is a faithful
                # combination, not an invented correction.
                total_days = sum((date.fromisoformat(r["period_end"]) - date.fromisoformat(r["period_start"])).days for r in group)
                merged["value"] = round(sum(
                    r["value"] * (date.fromisoformat(r["period_end"]) - date.fromisoformat(r["period_start"])).days
                    for r in group
                ) / total_days)
            else:
                merged["value"] = sum(r["value"] for r in group)
            rows.append(merged)

    fieldnames = [
        "club", "club_display_name", "cvr", "fiscal_year", "period_start",
        "period_end", "category", "item_code", "item_label_da", "item_label_en",
        "unit_type", "value", "currency_or_unit", "consolidation_scope", "source_file",
    ]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nWrote {len(rows)} rows to {out_path}")

    build_star_csvs(rows, OUTPUT_DIR)


def fmt_da_number(value, decimals=2):
    """Danish number format: comma as decimal separator (e.g. 466559000,00)."""
    return f"{value:.{decimals}f}".replace(".", ",")


def write_semicolon_csv(path, fieldnames, data_rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(fieldnames)
        writer.writerows(data_rows)


def build_star_csvs(rows, output_dir):
    """Mirrors ddl/*.sql's build_kimball_star(): dim_club/dim_time/
    dim_account/fact_financials as semicolon-delimited, comma-decimal
    CSVs (the Danish Excel/Power BI convention) - with the *same*
    deterministic surrogate-key assignment (sorted by natural key, 1..N)
    used there, so keys always match between these files and the
    SQL-built mart.* tables.
    """
    club_names = {}
    club_cvrs = {}
    periods = {}  # (start, end) -> fiscal_year
    items = {}    # item_code -> (label_da, label_en, category, unit_type)
    for r in rows:
        club_names.setdefault(r["club"], set()).add(r["club_display_name"])
        if r["cvr"]:
            club_cvrs.setdefault(r["club"], set()).add(r["cvr"])
        periods[(r["period_start"] or "", r["period_end"])] = r["fiscal_year"]
        items[r["item_code"]] = (r["item_label_da"], r["item_label_en"], r["category"], r["unit_type"])

    clubs_sorted = sorted(club_names)
    club_key = {c: i + 1 for i, c in enumerate(clubs_sorted)}
    write_semicolon_csv(
        output_dir / "dim_club.csv",
        ["club_key", "club_code", "club_name", "cvr"],
        [
            (club_key[c], c, max(club_names[c]), max(club_cvrs.get(c, [""])))
            for c in clubs_sorted
        ],
    )

    periods_sorted = sorted(periods, key=lambda p: (p[1], p[0]))
    time_key = {p: i + 1 for i, p in enumerate(periods_sorted)}
    time_dim_rows = []
    for (start, end), i in time_key.items():
        fiscal_year = periods[(start, end)]
        if start:
            period_type = "duration"
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        else:
            period_type = "instant"
            days = ""
        time_dim_rows.append((i, start, end, fiscal_year, period_type, days))
    time_dim_rows.sort(key=lambda r: r[0])
    write_semicolon_csv(
        output_dir / "dim_time.csv",
        ["time_key", "period_start", "period_end", "fiscal_year", "period_type", "period_length_days"],
        time_dim_rows,
    )

    items_sorted = sorted(items)
    account_key = {code: i + 1 for i, code in enumerate(items_sorted)}
    write_semicolon_csv(
        output_dir / "dim_account.csv",
        ["account_key", "item_code", "item_label_da", "item_label_en", "category", "unit_type"],
        [(account_key[code], code, *items[code]) for code in items_sorted],
    )

    fact_rows = [
        (
            club_key[r["club"]],
            time_key[(r["period_start"] or "", r["period_end"])],
            account_key[r["item_code"]],
            fmt_da_number(r["value"]),
            r["currency_or_unit"],
            r["consolidation_scope"],
        )
        for r in rows
    ]
    write_semicolon_csv(
        output_dir / "fact_financials.csv",
        ["club_key", "time_key", "account_key", "amount", "currency_or_unit", "consolidation_scope"],
        fact_rows,
    )

    print(
        f"Wrote Kimball star CSVs to {output_dir}: "
        f"{len(clubs_sorted)} clubs, {len(periods_sorted)} periods, "
        f"{len(items_sorted)} accounts, {len(fact_rows)} facts."
    )


if __name__ == "__main__":
    main()
