"""Compute the capacities of every model in every ocean medium (resumable).

    python pipeline/run_capacities.py MODELS_DIR COMPLETE_CSV LS2N_CSV OUT.jsonl [--workers N] [--media ...]

MODELS_DIR holds the SBML files (``.xml`` or ``.xml.gz``), one per MAG.
Every model gives one JSON line with its summary, the names and formulas of
its exchanged compounds and its results in the eight media. Models already
in OUT.jsonl are skipped, so an interrupted run continues where it stopped.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capacities as cp  # noqa: E402

MEDIA: list = []


def init(complete_csv: str, ls2n_csv: str, only_media: list[str] | None) -> None:
    global MEDIA
    MEDIA = [m for m in cp.ocean_media(complete_csv, ls2n_csv)
             if not only_media or m.id in only_media or m.base in only_media]


def unusable(lp: "cp.MemberLP", key: str) -> bool:
    """The model can never take up this medium compound."""
    u = lp.max_uptake(lp.medium_cols[key])
    return math.isfinite(u) and u <= cp.UPTAKE_TOL


def run_model(path: str) -> dict:
    started = time.time()
    model = cp.read_sbml(path)
    # compounds the model can actually exchange: the external metabolite is
    # used by some reaction besides its exchange (photons often are not)
    uses = (model.S != 0).sum(axis=1).A1
    present = {key for i, key in zip(model.ex_met, model.ex_key) if uses[i] > 1}
    results, cache = {}, {}
    solved = {}
    for medium in MEDIA:
        # media that differ only in compounds the model cannot exchange give
        # the same problem: solve it once
        signature = tuple(sorted((k, b) for k, b in medium.bounds.items() if k in present))
        same = cache.get(signature)
        if same is None:
            # a medium that lacks only compounds that the model can never take
            # up in a solved medium (photons for most MAGs) gives the same
            # results as that medium: every problem is a subset of its LP
            for prev in solved.values():
                extra = set(prev.bounds) - set(medium.bounds)
                if set(medium.bounds) - set(prev.bounds) or any(prev.bounds[k] != b for k, b in medium.bounds.items()):
                    continue
                lp = cp.MemberLP(model, prev)
                if all(k not in lp.medium_cols or unusable(lp, k) for k in extra):
                    same = prev.id
                    break
        if same is not None:
            res = dict(results[same])
            res["medium"] = medium.id
            res["same_as"] = same
        else:
            res = cp.analyse(model, medium)
            cache[signature] = medium.id
            solved[medium.id] = medium
        results[medium.id] = res
    return {
        "model": cp.model_summary(model),
        "compounds": cp.compound_info(model),
        "results": results,
        "seconds": round(time.time() - started, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models_dir")
    parser.add_argument("complete_csv")
    parser.add_argument("ls2n_csv")
    parser.add_argument("out")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--only", nargs="*", help="model IDs to run (default: all)")
    parser.add_argument("--media", nargs="*", help="medium IDs or bases (complete, ls2n) to run (default: all eight)")
    args = parser.parse_args()

    paths = sorted(glob.glob(os.path.join(args.models_dir, "*.xml.gz")) + glob.glob(os.path.join(args.models_dir, "*.xml")))
    if args.only:
        wanted = set(args.only)
        paths = [p for p in paths if os.path.basename(p).split(".")[0] in wanted]
    done = set()
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    done.add(json.loads(line)["model"]["id"])
    todo = [p for p in paths if os.path.basename(p).split(".")[0] not in done]
    print(f"{len(paths)} models, {len(done)} done, {len(todo)} to run on {args.workers} workers", flush=True)
    started = time.time()
    with Pool(args.workers, initializer=init, initargs=(args.complete_csv, args.ls2n_csv, args.media)) as pool, \
            open(args.out, "a", encoding="utf-8") as out:
        for k, rec in enumerate(pool.imap_unordered(run_model, todo), 1):
            out.write(json.dumps(rec, separators=(",", ":")) + "\n")
            out.flush()
            if k % 25 == 0 or k == len(todo):
                rate = (time.time() - started) / k
                print(f"{k}/{len(todo)} ({rate:.1f} s/model wall, ETA {rate * (len(todo) - k) / 60:.0f} min)", flush=True)


if __name__ == "__main__":
    main()
