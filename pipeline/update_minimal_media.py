"""Recompute only the minimal media of an existing capacities file (resumable).

    python pipeline/update_minimal_media.py MODELS_DIR COMPLETE_CSV LS2N_CSV IN.jsonl OUT.jsonl [--workers N]

Reads the records written by run_capacities.py and writes them to OUT.jsonl
with ``minimal_medium`` recomputed by the current ``MemberLP.minimal_medium``
(all minimal media, up to ``--cap`` per MAG and medium); everything else is
kept. run_capacities.py gives the same result from scratch; this script only
saves recomputing growth, essentiality and products. Media whose results are
copied from another medium (``same_as``) keep the copy. Models already in
OUT.jsonl are skipped.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capacities as cp  # noqa: E402

MEDIA: dict = {}
MODELS_DIR = ""
CAP = cp.MIN_MEDIA_CAP


def init(models_dir: str, complete_csv: str, ls2n_csv: str, cap: int) -> None:
    global MEDIA, MODELS_DIR, CAP
    MEDIA = {m.id: m for m in cp.ocean_media(complete_csv, ls2n_csv)}
    MODELS_DIR, CAP = models_dir, cap


def model_path(mag: str) -> str:
    for ext in (".xml.gz", ".xml"):
        path = os.path.join(MODELS_DIR, mag + ext)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(mag)


def run_record(line: str) -> dict:
    started = time.time()
    rec = json.loads(line)
    model = cp.read_sbml(model_path(rec["model"]["id"]))
    for mid, res in rec["results"].items():
        if "same_as" in res or not res.get("grows"):
            continue
        lp = cp.MemberLP(model, MEDIA[mid])
        lp.set_budgets(True)
        st, mu = lp.maximize(model.bio)
        if st != "optimal" or abs(mu - res["mu"]) > 1e-6 * max(1.0, mu):
            raise RuntimeError(f"{rec['model']['id']} {mid}: mu {mu} differs from the stored {res['mu']}")
        res["minimal_medium"] = lp.minimal_medium(cp.FLOOR_FRACTION * mu, res["essential"], CAP)
    for mid, res in rec["results"].items():
        if "same_as" in res:
            res["minimal_medium"] = rec["results"][res["same_as"]]["minimal_medium"]
    rec["seconds_minimal_media"] = round(time.time() - started, 2)
    return rec


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models_dir")
    parser.add_argument("complete_csv")
    parser.add_argument("ls2n_csv")
    parser.add_argument("inp")
    parser.add_argument("out")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--cap", type=int, default=cp.MIN_MEDIA_CAP, help="most minimal media per MAG and medium")
    parser.add_argument("--only", nargs="*", help="model IDs to run (default: all)")
    args = parser.parse_args()

    done = set()
    if os.path.exists(args.out):
        with open(args.out, encoding="utf-8") as handle:
            done = {json.loads(line)["model"]["id"] for line in handle if line.strip()}
    with open(args.inp, encoding="utf-8") as handle:
        lines = [line for line in handle if line.strip()]
    todo = [line for line in lines
            if json.loads(line)["model"]["id"] not in done
            and (not args.only or json.loads(line)["model"]["id"] in args.only)]
    print(f"{len(lines)} models, {len(done)} done, {len(todo)} to run on {args.workers} workers", flush=True)
    started = time.time()
    with Pool(args.workers, initializer=init, initargs=(args.models_dir, args.complete_csv, args.ls2n_csv, args.cap)) as pool, \
            open(args.out, "a", encoding="utf-8") as out:
        for k, rec in enumerate(pool.imap_unordered(run_record, todo, chunksize=1), 1):
            out.write(json.dumps(rec, separators=(",", ":")) + "\n")
            out.flush()
            if k % 25 == 0 or k == len(todo):
                rate = (time.time() - started) / k
                print(f"{k}/{len(todo)} ({rate:.1f} s/model wall, ETA {rate * (len(todo) - k) / 60:.0f} min)", flush=True)


if __name__ == "__main__":
    main()
