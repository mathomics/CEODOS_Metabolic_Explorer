# CEODOS Metabolic Explorer

A web page to explore the metabolic capacities of the 1,375 CEODOS
metagenome-assembled genomes (MAGs) predicted by their curated genome-scale
metabolic models. For every MAG and each of eight ocean media it shows

- the **maximum specific growth rate** (µmax, h⁻¹) of the MAG alone,
- its **minimal requirements**: the essential medium compounds and a minimal
  medium (the smallest set of medium compounds that supports 20 % of µmax),
  with up to five alternative sets,
- its **producible products**: the maximum secretion rate of every candidate
  product with no growth requirement, at 20 % of µmax and at µmax.

The page also lists the media with their compositions, and every product
with the MAGs that can make it.

## Open the page

The site is the static folder [`docs/`](docs): plain HTML, CSS and
JavaScript with the results as data files, no server and no build step.

- **From a clone:** open `docs/index.html` in a browser (it works from disk),
  or serve the folder with `python -m http.server 8000 --directory docs` and
  open <http://localhost:8000>.
- **On GitHub Pages:** *Settings → Pages → Build and deployment → Deploy from a
  branch*, branch `main`, folder `/docs`. GitHub Pages on a private repository
  requires a paid GitHub plan for the organization.

Views: **Models** (the 1,375 MAGs with µmax, number of products, minimal
medium size and essential compounds in the selected medium; sortable,
searchable, CSV download), **Model** (growth in every medium, minimal
requirements and producible products), **Media** (the eight media and their
compounds), **Products** (how many MAGs make each product, and which), and
**Methods**.

## Data

- **Models:** `Models/gapseq/models/curated_final` of
  [`mathomics/tara_chile_metabolic_models`](https://github.com/mathomics/tara_chile_metabolic_models),
  commit `a9552d2e` (curation Steps 1–8; later commits only move FASTA files).
  Every MAG has two reconstructions: one gap-filled on the complete ocean
  medium (`complete_medium/`), used for the four complete media, and one
  gap-filled on the LS2N medium (`LS2N_medium/`), used for the four LS2N media.
- **Media:** [`pipeline/inputs/ocean_complete_media.csv`](pipeline/inputs/ocean_complete_media.csv)
  (125 compounds) and [`pipeline/inputs/ocean_ComBi_LS2N_media.csv`](pipeline/inputs/ocean_ComBi_LS2N_media.csv)
  (34 compounds), copied from `Models/gapseq/media`. Each comes with light and
  O₂, in the dark (no photons, `cpd11632`), without O₂ (`cpd00007`), and both.
- **Samples:** [`pipeline/inputs/sample_members.tsv`](pipeline/inputs/sample_members.tsv),
  the MAGs present in each of the 159 Tara Chile samples (as in the
  phenotypeCom community runs); the page shows in how many samples each MAG
  is present.

## Method in short

Each MAG is solved alone with the single-member problem of phenotypeCom's
growth and product QC: medium compounds can be taken up at most at 100
mmol gDW⁻¹ h⁻¹, other compounds can only be secreted, and the gross uptake of
C, N, P and S atoms is limited by budgets (18.048, 2.654, 0.237 and 0.062
mmol atom gDW⁻¹ h⁻¹). All LPs and MILPs are solved with HiGHS. The Methods
view of the page gives the full definitions.

## Results at a glance

| Medium | MAGs that grow | median µmax (h⁻¹) |
| --- | ---: | ---: |
| complete, light, oxic | 1,375 | 0.115 |
| complete, dark, oxic | 1,368 | 0.114 |
| complete, light, anoxic | 184 | 0.064 |
| complete, dark, anoxic | 175 | 0.063 |
| LS2N, light, oxic | 1,375 | 0.0100 |
| LS2N, dark, oxic | 1,365 | 0.0098 |
| LS2N, light, anoxic | 152 | 0.0085 |
| LS2N, dark, anoxic | 140 | 0.0076 |

Median µmax is over the MAGs that grow. µmax on the light oxic media agrees
with the budgeted growth of the models repository's
`curated_models_summary.tsv` to within 5 × 10⁻⁷ h⁻¹ for every MAG.

## Result tables

[`results/`](results) holds the same results as tab-separated tables:

| File | Content |
| --- | --- |
| `growth_rates.tsv` | µmax with and without uptake budgets, per MAG and medium |
| `essential_compounds.tsv` | essential compounds per MAG and medium |
| `minimal_media.tsv` | minimal media (alternative sets) per MAG and medium |
| `growth_without_compound.tsv` | fraction of µmax left without each compound that lowers it |
| `products.tsv.gz` | maximum secretion of each producible product, in the three growth conditions |
| `media.tsv` | composition of the eight media |
| `capacities_*.jsonl.gz` | raw output of the pipeline, one JSON record per model |

## Rebuild the results

Requirements: Python ≥ 3.9 with `numpy`, `scipy` and `highspy`
([`pipeline/requirements.txt`](pipeline/requirements.txt)). Get the two model
folders (about 160 MB each) with a sparse clone of the models repository:

```bash
git clone --filter=blob:none --no-checkout https://github.com/mathomics/tara_chile_metabolic_models.git models
cd models
git sparse-checkout set --no-cone /Models/gapseq/models/curated_final/
git checkout a9552d2e
cd ..
```

Then, from this repository (about 23 CPU hours, 2.5 hours on 10 cores):

```bash
M=../models/Models/gapseq/models/curated_final
IN=pipeline/inputs
python pipeline/run_capacities.py $M/complete_medium $IN/ocean_complete_media.csv $IN/ocean_ComBi_LS2N_media.csv \
  pipeline/work/capacities_complete.jsonl --media complete --workers 10
python pipeline/run_capacities.py $M/LS2N_medium $IN/ocean_complete_media.csv $IN/ocean_ComBi_LS2N_media.csv \
  pipeline/work/capacities_ls2n.jsonl --media ls2n --workers 10
python pipeline/build_site.py pipeline/work/capacities_complete.jsonl $IN/ocean_complete_media.csv \
  $IN/ocean_ComBi_LS2N_media.csv $M/curated_models_summary.tsv --ls2n pipeline/work/capacities_ls2n.jsonl \
  --samples $IN/sample_members.tsv --models-commit a9552d2e --site docs --results results
```

`run_capacities.py` is resumable (models already in its output are skipped).
`build_site.py` writes `docs/data/` and `results/`, and checks µmax on the
light oxic media against the budgeted growth of `curated_models_summary.tsv`.
