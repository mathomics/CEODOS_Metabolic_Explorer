"""Turn the capacity results into the explorer's data files and result tables.

    python pipeline/build_site.py COMPLETE.jsonl COMPLETE_CSV LS2N_CSV SUMMARY_TSV \
        [--ls2n LS2N.jsonl] [--samples SAMPLES_TSV] [--models-commit HASH] [--site docs] [--results results]

COMPLETE.jsonl and LS2N.jsonl are the outputs of run_capacities.py for the
reconstructions gap-filled on the complete and on the LS2N medium. The
complete media take their results from the first, the LS2N media from the
second (from the first when --ls2n is not given).

Writes
  docs/data/catalog.js              models, media, compounds and summaries
  docs/data/models/<MAG>.js         one file per model (loaded on demand)
  docs/data/products/<medium>.js    producers of every product (loaded on demand)
  results/*.tsv(.gz)                the same results as plain tables
The data files are JavaScript (``CEODOS.receive(...)``) rather than JSON so
that the page also works when opened straight from disk.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import io
import json
import os
import shutil
import statistics
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capacities as cp  # noqa: E402

# ModelSEED short names that are hard to read
NAME_OVERRIDES = {
    "cpd00104": "Biotin",
    "cpd00540": "Glycine betaine",
    "cpd00644": "Pantothenate",
    "cpd00309": "Xanthine",
    "cpd00443": "4-Aminobenzoate",
    "cpd11632": "Photons (hn)",
    "cpd10516": "Fe3+",
    "cpd10515": "Fe2+",
    "cpd00158": "Cellobiose",
    "cpd00276": "D-Glucosamine",
    "cpd00324": "Methanethiol",
    "cpd01080": "Octadecanoate",
    "cpd01741": "Dodecanoate",
    "cpd00359": "Indole",
    "cpd00811": "Trimethylamine N-oxide",
    "cpd00254": "Mg2+",
    "cpd00268": "Thiosulfate",
    "cpd11451": "Menaquinol 7",
    "cpd00013": "NH3",
    "cpd00242": "H2CO3",
}

MEDIUM_LABELS = {"complete": "Complete ocean medium", "ls2n": "LS2N minimal marine medium"}
PRODUCT_MODES = ("nogrowth", "growth20", "growthmax")
FIRST_MEDIUM_COLUMN = 9  # catalog rows: id, domain, samples, 3 + 3 reconstruction counts, then MEDIUM_FIELDS per medium
MEDIUM_FIELDS = ["mu", "n_products_nogrowth", "n_products_growth20", "minimal_size", "n_minimal_media", "n_essential"]


def js(path: str, kind: str, payload) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"CEODOS.receive({json.dumps(kind)},")
        json.dump(payload, handle, separators=(",", ":"), ensure_ascii=False)
        handle.write(");\n")


def tsv(path: str, header: list[str], rows) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if path.endswith(".gz"):
        # mtime 0: the same table gives the same bytes on every build
        raw = gzip.GzipFile(path, "wb", mtime=0)
        handle = io.TextIOWrapper(raw, encoding="utf-8", newline="")
    else:
        handle = open(path, "w", encoding="utf-8", newline="")
    with handle:
        w = csv.writer(handle, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("capacities")
    p.add_argument("complete_csv")
    p.add_argument("ls2n_csv")
    p.add_argument("summary_tsv")
    p.add_argument("--ls2n", help="results of the reconstructions gap-filled on LS2N")
    p.add_argument("--samples", help="sample membership table (sample_id, member_id)")
    p.add_argument("--models-commit", default="")
    p.add_argument("--site", default="docs")
    p.add_argument("--results", default="results")
    a = p.parse_args()

    media = cp.ocean_media(a.complete_csv, a.ls2n_csv)
    medium_ids = [m.id for m in media]

    def read(path):
        out = {}
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rec = json.loads(line)
                    out[rec["model"]["id"]] = rec
        return out

    sets = {"complete": read(a.capacities)}
    sets["ls2n"] = read(a.ls2n) if a.ls2n else sets["complete"]
    reconstruction = {"complete": "complete_medium", "ls2n": "LS2N_medium" if a.ls2n else "complete_medium"}
    ids = sorted(set(sets["complete"]) & set(sets["ls2n"]))
    index = {mid: k for k, mid in enumerate(ids)}
    records = [sets["complete"][mid] for mid in ids]
    base_of = {m.id: m.base for m in media}

    summary_growth = {}

    domains = {}
    with open(a.summary_tsv, encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            domains[row["mag"]] = row["domain"]
            summary_growth[row["mag"]] = {"complete": row.get("complete_pheno_growth_after"), "ls2n": row.get("ls2n_pheno_growth_after")}

    samples = Counter()
    n_samples = 0
    if a.samples:
        seen = set()
        with open(a.samples, encoding="utf-8") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                seen.add(row["sample_id"])
                samples[row["member_id"]] += 1
        n_samples = len(seen)

    # compound names and formulas: most common across models, then medium names
    names, formulas = defaultdict(Counter), defaultdict(Counter)
    for recs in {id(v): v for v in sets.values()}.values():
        for r in recs.values():
            for key, info in r["compounds"].items():
                names[key][info["name"]] += 1
                formulas[key][info["formula"]] += 1
    for m in media:
        for key, name in m.names.items():
            names[key][name] += 0
    compounds = {}
    for key in sorted(set(names) | set(formulas)):
        name = NAME_OVERRIDES.get(key) or (names[key].most_common(1)[0][0] if names[key] else key)
        formula = formulas[key].most_common(1)[0][0] if formulas[key] else ""
        compounds[key] = [name, formula]

    # ---- per-model files and catalog rows
    site_data = os.path.join(a.site, "data")
    if os.path.isdir(os.path.join(site_data, "models")):
        shutil.rmtree(os.path.join(site_data, "models"))
    producers = {mid: defaultdict(list) for mid in medium_ids}
    essential_count = {mid: Counter() for mid in medium_ids}
    core_count = {mid: Counter() for mid in medium_ids}   # MAGs with the compound in every minimal medium
    any_count = {mid: Counter() for mid in medium_ids}    # MAGs with the compound in some minimal medium
    rows = []
    growth_rows, essential_rows, minimal_rows, product_rows, removal_rows = [], [], [], [], []
    minimal_summary_rows = []
    failures = 0
    check = defaultdict(list)
    issues = Counter()
    for mag in ids:
        mdl = sets["complete"][mag]["model"]
        detail = {
            "id": mag,
            "domain": domains.get(mag, ""),
            "n_samples": samples.get(mag, 0),
            **{k: mdl[k] for k in ("n_reactions", "n_metabolites", "n_genes", "n_exchanges", "biomass", "biomass_name")},
            "reconstructions": {base: {"folder": reconstruction[base], **{k: sets[base][mag]["model"][k] for k in
                                ("n_reactions", "n_metabolites", "n_genes", "n_exchanges")}} for base in ("complete", "ls2n")},
            "media": {},
        }
        row = [mag, domains.get(mag, ""), samples.get(mag, 0)]
        for base in ("complete", "ls2n"):
            row += [sets[base][mag]["model"][k] for k in ("n_reactions", "n_genes", "n_exchanges")]
        for mid in medium_ids:
            base = base_of[mid]
            res = sets[base][mag]["results"][mid]
            ref = summary_growth.get(mag, {}).get(base)
            own = reconstruction[base] == {"complete": "complete_medium", "ls2n": "LS2N_medium"}[base]
            if mid == f"{base}_light_oxic" and own and ref not in (None, "", "Na"):
                # the curation summary has the budgeted growth of each set on its own medium
                check[base].append(abs(res["mu"] - float(ref)))
            failures += len(res.get("failed", []))
            mm = res.get("minimal_medium") or {}
            prods = {}
            for key, vals in sorted(res["products"].items()):
                prods[key] = [vals.get(mode) for mode in PRODUCT_MODES]
                producers[mid][key].append([index[mag]] + prods[key])
                product_rows.append([mag, mid, key, compounds[key][0]] + ["" if v is None else v for v in prods[key]])
            alt_sets = [sorted(x) for x in (mm.get("sets") or [])]
            core = sorted(set.intersection(*map(set, alt_sets))) if alt_sets else []
            detail["media"][mid] = {
                "reconstruction": reconstruction[base],
                "mu": res["mu"],
                "mu_nobudget": res["mu_nobudget"],
                "grows": res["grows"],
                "essential": res["essential"],
                "growth_without": res["growth_without"],
                # sets: what each minimal medium adds to core (the compounds in all of them)
                "minimal": {"status": mm.get("status"), "size": mm.get("size"), "n": len(alt_sets),
                            "complete": mm.get("complete"), "stop": mm.get("stop"), "core": core,
                            "sets": [[c for c in x if c not in core] for x in alt_sets],
                            "verified": all(mm.get("verified") or [True])} if res["grows"] else None,
                "products": prods,
                "n_candidates": res["n_candidates"],
            }
            if res.get("same_as"):
                detail["media"][mid]["same_as"] = res["same_as"]
            n_ng = sum(1 for v in prods.values() if v[0] is not None)
            n_g20 = sum(1 for v in prods.values() if v[1] is not None)
            row += [res["mu"], n_ng, n_g20 if res["grows"] else None,
                    mm.get("size") if res["grows"] else None, len(alt_sets) if res["grows"] else None,
                    len(res["essential"]) if res["grows"] else None]
            growth_rows.append([mag, mid, reconstruction[base], res["mu"], res["mu_nobudget"], int(res["grows"])])
            for key in res["essential"]:
                essential_count[mid][key] += 1
                essential_rows.append([mag, mid, key, compounds[key][0]])
            for k_set, s_set in enumerate(alt_sets):
                if set(res["essential"]) - set(s_set):
                    issues["minimal set without an essential compound"] += 1
                if mm.get("verified") is not None and not mm["verified"][k_set]:
                    issues["minimal set not verified by LP"] += 1
            if res["grows"] and mm.get("status") != "optimal":
                issues[f"minimal medium {mm.get('status')}"] += 1
            if res["grows"] and not res.get("same_as") and not mm.get("complete"):
                issues[f"minimal media not all enumerated ({mm.get('stop')})"] += 1
            if res.get("growthmax_slack"):
                issues["at-max-growth floor needed a larger slack"] += 1
            if alt_sets:
                for key in core:
                    core_count[mid][key] += 1
                for key in set().union(*alt_sets):
                    any_count[mid][key] += 1
                for alt, s_set in enumerate(alt_sets, 1):
                    minimal_rows.append([mag, mid, alt, ";".join(s_set)])
                minimal_summary_rows.append([mag, mid, mm.get("size"), len(alt_sets), int(bool(mm.get("complete"))),
                                             mm.get("stop"), len(core), len(res["essential"])])
            for key, ratio in res["growth_without"].items():
                removal_rows.append([mag, mid, key, compounds[key][0], ratio])
        js(os.path.join(site_data, "models", f"{mag}.js"), "model", detail)
        rows.append(row)

    # ---- media
    media_out = []
    for m in media:
        k = medium_ids.index(m.id)
        col = FIRST_MEDIUM_COLUMN + len(MEDIUM_FIELDS) * k
        mus = [row[col] for row in rows if row[col] is not None and row[col] > cp.GROWTH_TOL]
        media_out.append({
            "id": m.id,
            "base": m.base,
            "label": f"{MEDIUM_LABELS[m.base]} · {'light' if m.light else 'dark'} · {'oxic' if m.oxic else 'anoxic'}",
            "short": f"{'Complete' if m.base == 'complete' else 'LS2N'} · {'light' if m.light else 'dark'} · {'O₂' if m.oxic else 'no O₂'}",
            "reconstruction": reconstruction[m.base],
            "light": m.light,
            "oxic": m.oxic,
            "n_grow": len(mus),
            "median_mu": statistics.median(mus) if mus else None,
            "compounds": [[key, b, essential_count[m.id][key], core_count[m.id][key], any_count[m.id][key]]
                          for key, b in sorted(m.bounds.items())],
        })
        for key, _ in m.bounds.items():
            compounds.setdefault(key, [m.names.get(key, key), ""])

    # ---- products per medium
    if os.path.isdir(os.path.join(site_data, "products")):
        shutil.rmtree(os.path.join(site_data, "products"))
    product_index = {}
    for mid in medium_ids:
        js(os.path.join(site_data, "products", f"{mid}.js"), "products", {"medium": mid, "producers": producers[mid]})
        for key, lst in producers[mid].items():
            entry = product_index.setdefault(key, {})
            entry[mid] = [sum(1 for x in lst if x[1] is not None), sum(1 for x in lst if x[2] is not None),
                          sum(1 for x in lst if x[3] is not None)]

    catalog = {
        "generated": dt.date.today().isoformat(),
        "models_commit": a.models_commit,
        "n_samples": n_samples,
        "settings": {
            "budgets": cp.BUDGETS,
            "bound_inf": cp.BOUND_INF,
            "growth_tol": cp.GROWTH_TOL,
            "prod_tol": cp.PROD_TOL,
            "floor_fraction": cp.FLOOR_FRACTION,
            "mip_time_limit": cp.MIP_TIME_LIMIT,
            "min_media_cap": cp.MIN_MEDIA_CAP,
            "min_media_time": cp.MIN_MEDIA_TIME,
        },
        "media": media_out,
        "compounds": compounds,
        "products": product_index,
        "row_fields": ["id", "domain", "n_samples", "complete:n_reactions", "complete:n_genes", "complete:n_exchanges",
                       "ls2n:n_reactions", "ls2n:n_genes", "ls2n:n_exchanges"],
        "medium_fields": MEDIUM_FIELDS,
        "models": rows,
    }
    js(os.path.join(site_data, "catalog.js"), "catalog", catalog)

    # ---- plain tables
    res_dir = a.results
    tsv(os.path.join(res_dir, "growth_rates.tsv"), ["mag", "medium", "reconstruction", "mu_max_budgets", "mu_max_no_budgets", "grows"], growth_rows)
    tsv(os.path.join(res_dir, "essential_compounds.tsv"), ["mag", "medium", "compound", "name"], essential_rows)
    tsv(os.path.join(res_dir, "minimal_media.tsv.gz"), ["mag", "medium", "minimal_medium", "compounds"], minimal_rows)
    tsv(os.path.join(res_dir, "minimal_media_summary.tsv"),
        ["mag", "medium", "size", "n_minimal_media", "all_enumerated", "stop", "n_in_all", "n_essential"], minimal_summary_rows)
    tsv(os.path.join(res_dir, "growth_without_compound.tsv"), ["mag", "medium", "compound", "name", "growth_fraction"], removal_rows)
    tsv(os.path.join(res_dir, "products.tsv.gz"), ["mag", "medium", "compound", "name", "max_nogrowth", "max_growth20", "max_growthmax"], product_rows)
    tsv(os.path.join(res_dir, "media.tsv"), ["medium", "compound", "name", "max_uptake"],
        [[m.id, key, compounds[key][0], b] for m in media for key, b in sorted(m.bounds.items())])
    print(f"{len(records)} models, {len(medium_ids)} media, {len(compounds)} compounds, {failures} failed LPs")
    for issue, n in sorted(issues.items()):
        print(f"  {issue}: {n}")
    for base, diffs in check.items():
        diffs.sort()
        print(f"  {base}: |mu - summary pheno growth| median {statistics.median(diffs):.2e}, max {diffs[-1]:.2e}, "
              f"> 1e-4 in {sum(d > 1e-4 for d in diffs)} of {len(diffs)} (summary is from before curation Step 8)")
    for m in media_out:
        print(f"  {m['id']:22s} grow {m['n_grow']:5d}  median mu {m['median_mu']}")


if __name__ == "__main__":
    main()
