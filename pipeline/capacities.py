"""Single-MAG metabolic capacities of the CEODOS models in the ocean media.

For every model and medium this module computes, with HiGHS:

* the maximum specific growth rate, with and without the gross C/N/P/S
  uptake budgets of phenotypeCom;
* the essential medium compounds (without them the MAG cannot grow) and the
  growth left when each compound taken up at maximum growth is removed;
* its minimal media: every smallest set of medium compounds with which the
  MAG still reaches a fraction of its maximum growth (MILP enumeration with
  no-good cuts, as in EMAF);
* the maximum secretion of every candidate product with no growth
  requirement, at a fraction of the maximum growth, and at maximum growth
  (mu >= mu_max (1 - 1e-9); an absolute slack would let slow growers trade a
  visible share of their growth for products).

The LP is the single-member problem of phenotypeCom's growth and product QC:
exchanges are the single-metabolite reactions whose ID starts with ``EX_``
(the drain of the biomass metabolite stays inside the model), medium
compounds can be taken up at most at their ``maxFlux``, other compounds can
only be secreted, every exchange can secrete up to 1000, and the gross
uptake of C, N, P and S atoms is limited by the budgets.
"""

from __future__ import annotations

import csv
import gzip
import math
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import highspy
import numpy as np
import scipy.sparse as sp

BOUND_INF = 1000.0
BUDGETS = {"C": 6 * 3.008, "N": 2.654, "P": 0.237, "S": 0.062}  # mmol atom / gDW / h
PRODUCT_ELEMENTS = ("C", "N", "P", "S")
OXYGEN_IDS = {"cpd00007", "o2"}
PHOTON_IDS = {"cpd11632", "photon"}
GROWTH_TOL = 1e-6        # a MAG grows when its maximum growth exceeds it (1/h)
PROD_TOL = 1e-6          # a product is producible when its maximum exceeds it
UPTAKE_TOL = 1e-9        # a compound is taken up when its uptake exceeds it
FLOOR_FRACTION = 0.2     # growth floor of the products and of the minimal medium
MAX_GROWTH_SLACKS = (1e-9, 1e-7, 1e-6)  # relative slack below mu_max, tried in order
MIP_TIME_LIMIT = 120.0   # seconds per minimal-medium MILP
MIN_MEDIA_CAP = 1000     # most minimal media enumerated per MAG and medium
MIN_MEDIA_TIME = 1800.0  # CPU seconds per MAG and medium for the whole enumeration

NS = {
    "s": "http://www.sbml.org/sbml/level3/version1/core",
    "fbc": "http://www.sbml.org/sbml/level3/version1/fbc/version2",
}
FBC = "{%s}" % NS["fbc"]
_ATOM = re.compile(r"([A-Z][a-z]?)(\d*\.?\d*)")


def compound_key(species_id: str) -> str:
    """M_cpd00027_e0 -> cpd00027 (phenotypeCom's medium key)."""
    key = species_id.lower()
    key = re.sub(r"^m_", "", key)
    return re.sub(r"_(e\d*|ext)$", "", key)


def atom_counts(formula: str) -> dict[str, float]:
    counts: dict[str, float] = {}
    for element, number in _ATOM.findall(formula or ""):
        counts[element] = counts.get(element, 0.0) + (float(number) if number else 1.0)
    return counts


# --------------------------------------------------------------------------- media


@dataclass
class Medium:
    id: str
    base: str
    light: bool
    oxic: bool
    bounds: dict[str, float]        # compound -> maximum uptake (positive)
    names: dict[str, str]


def read_medium_csv(path: str) -> tuple[dict[str, float], dict[str, str]]:
    bounds, names = {}, {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            compound = (row.get("compound") or row.get("compounds")).strip()
            bounds[compound.lower()] = abs(float(row["maxFlux"]))
            names[compound.lower()] = row["name"].strip()
    return bounds, names


def ocean_media(complete_csv: str, ls2n_csv: str) -> list[Medium]:
    """The eight ocean media: two bases, each with and without photons and O2."""
    media = []
    for base, path in (("complete", complete_csv), ("ls2n", ls2n_csv)):
        bounds, names = read_medium_csv(path)
        for light in (True, False):
            for oxic in (True, False):
                b = dict(bounds)
                if not light:
                    for c in PHOTON_IDS:
                        b.pop(c, None)
                if not oxic:
                    for c in OXYGEN_IDS:
                        b.pop(c, None)
                mid = f"{base}_{'light' if light else 'dark'}_{'oxic' if oxic else 'anoxic'}"
                media.append(Medium(mid, base, light, oxic, b, names))
    return media


# --------------------------------------------------------------------------- model


@dataclass
class Model:
    id: str
    rxns: list[str]
    rxn_names: list[str]
    mets: list[str]
    met_names: list[str]
    formulas: list[str]
    S: sp.csc_matrix
    lb: np.ndarray
    ub: np.ndarray
    bio: int
    exchanges: list[int]          # column indices
    ex_met: list[int]             # metabolite of each exchange
    ex_coef: list[float]          # its coefficient in the exchange
    ex_key: list[str]             # medium key of each exchange
    n_genes: int
    meta: dict = field(default_factory=dict)


def read_sbml(path: str, model_id: str | None = None) -> Model:
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rb") as handle:
        root = ET.parse(handle).getroot()
    model = root.find("s:model", NS)
    params = {}
    for p in model.iterfind("s:listOfParameters/s:parameter", NS):
        value = p.get("value")
        params[p.get("id")] = float(value.replace("INF", "inf")) if value else 0.0
    mets, met_names, formulas, met_index = [], [], [], {}
    for s in model.iterfind("s:listOfSpecies/s:species", NS):
        met_index[s.get("id")] = len(mets)
        mets.append(s.get("id"))
        met_names.append(re.sub(r"-[a-z]\d$", "", s.get("name") or s.get("id")))
        formulas.append((s.get(FBC + "chemicalFormula") or "").strip())
    rxns, rxn_names, lbs, ubs = [], [], [], []
    rows, cols, vals = [], [], []
    for j, r in enumerate(model.iterfind("s:listOfReactions/s:reaction", NS)):
        rxns.append(re.sub(r"^R_", "", r.get("id")))
        rxn_names.append(r.get("name") or "")
        lbs.append(params.get(r.get(FBC + "lowerFluxBound"), -BOUND_INF))
        ubs.append(params.get(r.get(FBC + "upperFluxBound"), BOUND_INF))
        for tag, sign in (("listOfReactants", -1.0), ("listOfProducts", 1.0)):
            for ref in r.iterfind(f"s:{tag}/s:speciesReference", NS):
                rows.append(met_index[ref.get("species")])
                cols.append(j)
                vals.append(sign * float(ref.get("stoichiometry", "1")))
    S = sp.csc_matrix((vals, (rows, cols)), shape=(len(mets), len(rxns)))
    S.sum_duplicates()
    objective = [o.get(FBC + "reaction") for o in model.iter(FBC + "fluxObjective")
                 if float(o.get(FBC + "coefficient", "0")) != 0]
    if len(objective) != 1:
        raise ValueError(f"{path}: expected one objective reaction, found {len(objective)}")
    bio = rxns.index(re.sub(r"^R_", "", objective[0]))
    n_genes = sum(1 for _ in model.iter(FBC + "geneProduct"))
    lb = np.clip(np.array(lbs, float), -BOUND_INF, BOUND_INF)
    ub = np.clip(np.array(ubs, float), -BOUND_INF, BOUND_INF)

    # exchanges as phenotypeCom reads them (model.exchangeReactions)
    nnz = np.diff(S.indptr)
    is_ex = np.array([n == 1 and r.startswith("EX_") for n, r in zip(nnz, rxns)])
    is_ex[bio] = False
    if nnz[bio] != 1:
        Sr = S.tocsr()
        col = S[:, bio]
        for i in col.indices[col.data > 0]:
            users = Sr[i].indices
            drains = [u for u in users if is_ex[u]]
            if drains and all(u == bio or is_ex[u] for u in users):
                is_ex[drains] = False
    exchanges = [int(j) for j in np.flatnonzero(is_ex)]
    ex_met = [int(S.indices[S.indptr[j]]) for j in exchanges]
    ex_coef = [float(S.data[S.indptr[j]]) for j in exchanges]
    ex_key = [compound_key(mets[i]) for i in ex_met]
    mid = model_id or re.sub(r"\.xml(\.gz)?$", "", path.replace("\\", "/").split("/")[-1])
    return Model(mid, rxns, rxn_names, mets, met_names, formulas, S, lb, ub, bio,
                 exchanges, ex_met, ex_coef, ex_key, n_genes)


def is_candidate_product(key: str, formula: str) -> bool:
    """phenotypeCom's product classification (products.classify)."""
    if key in PHOTON_IDS:
        return False
    if not formula:
        return True                      # kept for review
    atoms = atom_counts(formula)
    if any(atoms.get(e, 0) > 0 for e in PRODUCT_ELEMENTS):
        return True
    return key in OXYGEN_IDS or formula == "O2"


# --------------------------------------------------------------------------- LP


class MemberLP:
    """phenotypeCom's single-member LP with uptake budgets, kept in one HiGHS
    instance so that consecutive solves start from the previous basis."""

    def __init__(self, model: Model, medium: Medium):
        self.model = model
        self.medium = medium
        n = len(model.rxns)
        lb, ub = model.lb.copy(), model.ub.copy()
        lb[model.bio], ub[model.bio] = 0.0, BOUND_INF
        self.medium_cols: dict[str, int] = {}
        budgeted = []
        for j, i, s, key in zip(model.exchanges, model.ex_met, model.ex_coef, model.ex_key):
            uptake = medium.bounds.get(key)
            lb[j] = -uptake if uptake is not None else 0.0
            ub[j] = BOUND_INF
            if uptake is not None:
                self.medium_cols[key] = j
            atoms = atom_counts(model.formulas[i])
            coefs = [atoms.get(e, 0.0) for e in BUDGETS]
            if any(coefs):
                budgeted.append((j, s, coefs))
        self.base_lb, self.base_ub = lb, ub
        m = len(budgeted)
        nrow_s = model.S.shape[0]
        # columns: v (n), w (m); rows: S v = 0, s v - w <= 0 (m), sum a w <= b (4)
        rows, cols, vals = [], [], []
        for k, (j, s, coefs) in enumerate(budgeted):
            rows += [nrow_s + k, nrow_s + k]
            cols += [j, n + k]
            vals += [s, -1.0]
            for e, a in enumerate(coefs):
                if a:
                    rows.append(nrow_s + m + e)
                    cols.append(n + k)
                    vals.append(a)
        S = model.S.tocoo()
        A = sp.csc_matrix(
            (np.concatenate([S.data, vals]), (np.concatenate([S.row, rows]), np.concatenate([S.col, cols]))),
            shape=(nrow_s + m + len(BUDGETS), n + m),
        )
        self.n, self.m, self.nrow_s = n, m, nrow_s
        self.budget_rows = list(range(nrow_s + m, nrow_s + m + len(BUDGETS)))
        row_lo = np.concatenate([np.zeros(nrow_s), np.full(m + len(BUDGETS), -highspy.kHighsInf)])
        row_up = np.concatenate([np.zeros(nrow_s), np.zeros(m), list(BUDGETS.values())])
        self.A = A
        self.col_lo = np.concatenate([lb, np.zeros(m)])
        self.col_up = np.concatenate([ub, np.full(m, BOUND_INF)])
        self.row_lo, self.row_up = row_lo, row_up
        self.h = self._new_highs()
        lp = self._lp(np.zeros(n + m))
        self.h.passModel(lp)
        self.h.changeObjectiveSense(highspy.ObjSense.kMaximize)
        self.cost_col: int | None = None

    def _lp(self, cost: np.ndarray) -> highspy.HighsLp:
        lp = highspy.HighsLp()
        lp.num_col_ = self.A.shape[1]
        lp.num_row_ = self.A.shape[0]
        lp.col_cost_ = cost
        lp.col_lower_ = self.col_lo
        lp.col_upper_ = self.col_up
        lp.row_lower_ = self.row_lo
        lp.row_upper_ = self.row_up
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_ = self.A.indptr
        lp.a_matrix_.index_ = self.A.indices
        lp.a_matrix_.value_ = self.A.data
        return lp

    @staticmethod
    def _new_highs() -> highspy.Highs:
        h = highspy.Highs()
        h.setOptionValue("output_flag", False)
        h.setOptionValue("random_seed", 0)
        h.setOptionValue("threads", 1)
        return h

    # -- modifiers
    def set_objective(self, col: int) -> None:
        if self.cost_col == col:
            return
        if self.cost_col is not None:
            self.h.changeColCost(self.cost_col, 0.0)
        self.h.changeColCost(col, 1.0)
        self.cost_col = col

    def set_bounds(self, col: int, lo: float, up: float) -> None:
        self.h.changeColBounds(col, lo, up)

    def set_budgets(self, on: bool) -> None:
        for e, row in enumerate(self.budget_rows):
            up = list(BUDGETS.values())[e] if on else highspy.kHighsInf
            self.h.changeRowBounds(row, -highspy.kHighsInf, up)

    def maximize(self, col: int) -> tuple[str, float]:
        self.set_objective(col)
        self.h.run()
        status = self.h.getModelStatus()
        if status == highspy.HighsModelStatus.kOptimal:
            return "optimal", float(self.h.getInfo().objective_function_value)
        if status == highspy.HighsModelStatus.kInfeasible:
            return "infeasible", math.nan
        # retry once from scratch (numerical trouble with a warm basis)
        self.h.clearSolver()
        self.h.run()
        status = self.h.getModelStatus()
        if status == highspy.HighsModelStatus.kOptimal:
            return "optimal", float(self.h.getInfo().objective_function_value)
        return self.h.modelStatusToString(status), math.nan

    def primal(self) -> np.ndarray:
        return np.asarray(self.h.getSolution().col_value)

    # -- minimal medium
    def max_uptake(self, col: int) -> float:
        """Largest uptake (-v) of an exchange in the current problem."""
        if self.cost_col is not None:
            self.h.changeColCost(self.cost_col, 0.0)
        self.h.changeColCost(col, -1.0)
        self.cost_col = None
        self.h.run()
        ok = self.h.getModelStatus() == highspy.HighsModelStatus.kOptimal
        value = float(self.h.getInfo().objective_function_value) if ok else math.nan
        self.h.changeColCost(col, 0.0)
        return value

    def growth_with(self, keys: set[str]) -> float:
        """Maximum growth when only the medium compounds in keys are available."""
        closed = [j for key, j in self.medium_cols.items() if key not in keys]
        for j in closed:
            self.set_bounds(j, 0.0, BOUND_INF)
        st, mu = self.maximize(self.model.bio)
        for j in closed:
            self.set_bounds(j, self.base_lb[j], self.base_ub[j])
        return mu if st == "optimal" else 0.0

    def minimal_medium(self, growth_floor: float, required=(), cap: int = MIN_MEDIA_CAP,
                       time_budget: float = MIN_MEDIA_TIME) -> dict:
        """All smallest sets of medium compounds that allow growth >= growth_floor.

        One binary y_j per medium compound, with v_j + M_j y_j >= 0. M_j is the
        largest uptake of the compound at the growth floor (with the whole
        medium), so that the integrality tolerance cannot leak a usable amount
        of a compound whose binary is (almost) zero; compounds that cannot be
        taken up at all are left out. The compounds in ``required`` (the
        essential ones: without any of them the MAG cannot grow at all) belong
        to every set, so their binaries are fixed to 1.

        A first MILP minimizes sum(y). Then sum(y) is fixed to that size and
        every set found is excluded with a no-good cut, until no other set of
        that size exists (``complete``), ``cap`` sets have been found, or the
        time runs out. Every set is checked with an LP.
        """
        c0 = time.process_time()   # CPU time: a suspended machine does not count
        bio = self.model.bio
        self.set_bounds(bio, growth_floor, BOUND_INF)
        big_m = {}
        for key in sorted(self.medium_cols):
            u = self.max_uptake(self.medium_cols[key])
            if math.isfinite(u) and u > UPTAKE_TOL:
                big_m[key] = min(u * (1 + 1e-6) + 1e-9, self.medium.bounds[key])
        self.set_bounds(bio, 0.0, BOUND_INF)
        keys = sorted(big_m)
        q = len(keys)
        n_lp = self.A.shape[1]
        rows, cols, vals = [], [], []
        for k, key in enumerate(keys):
            rows += [k, k]
            cols += [self.medium_cols[key], n_lp + k]
            vals += [1.0, big_m[key]]
        A = sp.vstack([
            sp.hstack([self.A, sp.csc_matrix((self.A.shape[0], q))]),
            sp.csc_matrix((vals, (rows, cols)), shape=(q, n_lp + q)),
        ]).tocsc()
        col_lo = np.concatenate([self.col_lo, np.zeros(q)])
        col_up = np.concatenate([self.col_up, np.ones(q)])
        col_lo[bio] = growth_floor
        for key, j in self.medium_cols.items():
            if key not in big_m:
                col_lo[j] = 0.0
        fixed = sorted(set(required) & set(keys))
        for key in fixed:
            col_lo[n_lp + keys.index(key)] = 1.0
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = A.shape[1], A.shape[0]
        lp.col_cost_ = np.concatenate([np.zeros(n_lp), np.ones(q)])
        lp.col_lower_, lp.col_upper_ = col_lo, col_up
        lp.row_lower_ = np.concatenate([self.row_lo, np.zeros(q)])
        lp.row_upper_ = np.concatenate([self.row_up, np.full(q, highspy.kHighsInf)])
        lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
        lp.a_matrix_.start_, lp.a_matrix_.index_, lp.a_matrix_.value_ = A.indptr, A.indices, A.data
        lp.integrality_ = [highspy.HighsVarType.kContinuous] * n_lp + [highspy.HighsVarType.kInteger] * q
        h = self._new_highs()
        h.setOptionValue("mip_abs_gap", 0.99)      # integer objective
        h.setOptionValue("mip_rel_gap", 0.0)
        h.setOptionValue("mip_feasibility_tolerance", 1e-9)
        h.passModel(lp)
        y_idx = np.arange(n_lp, n_lp + q, dtype=np.int32)
        found, verified, size, status, stop = [], [], None, "optimal", None
        retries = 0
        while True:
            left = time_budget - (time.process_time() - c0)
            if left <= 0:
                stop = "time_limit"
                break
            limit = min(MIP_TIME_LIMIT, left)
            # HiGHS measures time_limit on a wall clock that keeps running across runs
            h.setOptionValue("time_limit", h.getRunTime() + limit)
            c1 = time.process_time()
            h.run()
            st = h.getModelStatus()
            if (st == highspy.HighsModelStatus.kTimeLimit and time.process_time() - c1 < 0.5 * limit
                    and retries < 5):
                # the wall clock ran while the process did not (suspended machine,
                # overloaded CPU): solve again rather than stop early
                retries += 1
                continue
            if st == highspy.HighsModelStatus.kInfeasible and found:
                stop = "exhausted"
                break
            if st != highspy.HighsModelStatus.kOptimal:
                if not found:
                    status = h.modelStatusToString(st)
                stop = "time_limit" if st == highspy.HighsModelStatus.kTimeLimit else h.modelStatusToString(st)
                break
            y = np.asarray(h.getSolution().col_value)[n_lp:]
            chosen = [keys[k] for k in range(q) if y[k] > 0.5]
            if size is None:
                size = len(chosen)
                # from now on only sets of this size: a feasibility problem
                h.addRow(size, size, q, y_idx, np.ones(q))
                h.changeColsCost(q, y_idx, np.zeros(q))
            found.append(chosen)
            verified.append(bool(self.growth_with(set(chosen)) >= growth_floor * (1 - 1e-6)))
            if len(found) >= cap:
                stop = "cap"
                break
            # no-good cut: not this set again
            idx = np.array([n_lp + keys.index(c) for c in chosen], dtype=np.int32)
            h.addRow(-highspy.kHighsInf, len(chosen) - 1, len(idx), idx, np.ones(len(idx)))
        return {"status": status, "size": size, "sets": found, "verified": verified,
                "complete": stop == "exhausted", "stop": stop,
                "seconds": round(time.process_time() - c0, 2)}


# --------------------------------------------------------------------------- analysis


def sig(x: float, digits: int = 4) -> float:
    if x == 0 or not math.isfinite(x):
        return x
    return float(f"{x:.{digits}g}")


def analyse(model: Model, medium: Medium, min_media_cap: int = MIN_MEDIA_CAP) -> dict:
    lp = MemberLP(model, medium)
    bio = model.bio
    out: dict = {"medium": medium.id}

    lp.set_budgets(False)
    st, mu_nb = lp.maximize(bio)
    out["mu_nobudget"] = sig(mu_nb, 6) if st == "optimal" else None
    lp.set_budgets(True)
    st, mu = lp.maximize(bio)
    out["mu_status"] = st
    out["mu"] = sig(mu, 6) if st == "optimal" else None
    grows = st == "optimal" and mu > GROWTH_TOL
    out["grows"] = bool(grows)

    if grows:
        v = lp.primal()
        used = {key: -v[j] for key, j in lp.medium_cols.items() if v[j] < -UPTAKE_TOL}
        removal = {}
        for key in sorted(used):
            j = lp.medium_cols[key]
            lp.set_bounds(j, 0.0, BOUND_INF)
            st_k, mu_k = lp.maximize(bio)
            lp.set_bounds(j, lp.base_lb[j], lp.base_ub[j])
            ratio = (mu_k / mu) if st_k == "optimal" else 0.0
            if st_k == "infeasible":
                ratio = 0.0
            removal[key] = max(0.0, min(1.0, ratio))
        out["uptake_at_mu"] = {k: sig(x) for k, x in sorted(used.items())}
        out["growth_without"] = {k: sig(r) for k, r in removal.items() if r < 0.999}
        out["essential"] = sorted(k for k, r in removal.items() if r * mu <= GROWTH_TOL)
        out["minimal_medium"] = lp.minimal_medium(FLOOR_FRACTION * mu, out["essential"], min_media_cap)
    else:
        out["uptake_at_mu"], out["growth_without"], out["essential"] = {}, {}, []
        out["minimal_medium"] = None

    # products
    floors = [("nogrowth", 0.0)]
    if grows:
        floors += [("growth20", FLOOR_FRACTION * mu), ("growthmax", None)]
    candidates = [(j, key) for j, i, key in zip(model.exchanges, model.ex_met, model.ex_key)
                  if is_candidate_product(key, model.formulas[i])]
    candidates.sort(key=lambda t: model.rxns[t[0]])
    values: dict[str, dict[str, float]] = {}
    failed = []
    for name, floor in floors:
        if floor is None:
            for slack in MAX_GROWTH_SLACKS:
                lp.set_bounds(bio, mu * (1.0 - slack), BOUND_INF)
                if lp.maximize(bio)[0] == "optimal":
                    floor = mu * (1.0 - slack)
                    break
            if floor is None:
                failed.append(f"{name}:floor_infeasible")
                continue
            if slack > MAX_GROWTH_SLACKS[0]:
                out["growthmax_slack"] = slack
        lp.set_bounds(bio, floor, BOUND_INF)
        for j, key in candidates:
            st_j, x = lp.maximize(j)
            if st_j != "optimal":
                failed.append(f"{name}:{key}:{st_j}")
                continue
            if x > PROD_TOL:
                values.setdefault(key, {})[name] = sig(x)
    lp.set_bounds(bio, 0.0, BOUND_INF)
    out["products"] = values
    out["n_candidates"] = len(candidates)
    out["failed"] = failed
    return out


def model_summary(model: Model) -> dict:
    return {
        "id": model.id,
        "n_reactions": len(model.rxns),
        "n_metabolites": len(model.mets),
        "n_genes": model.n_genes,
        "n_exchanges": len(model.exchanges),
        "biomass": model.rxns[model.bio],
        "biomass_name": model.rxn_names[model.bio],
    }


def compound_info(model: Model) -> dict[str, dict]:
    info = {}
    for i, key in zip(model.ex_met, model.ex_key):
        info[key] = {"name": model.met_names[i], "formula": model.formulas[i]}
    return info
