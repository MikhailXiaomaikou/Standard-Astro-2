# Scientific data licenses and acknowledgements

The Apache-2.0 license in the repository root covers Standard Astro source
code and project-authored documentation. It does **not** automatically cover
third-party catalogues, likelihood tables, chains, images, papers, or other
scientific data.

Every executable dataset or imported analysis product must record:

- the producing collaboration and release;
- the official source URL and citation;
- the upstream license or data-use policy;
- whether redistribution is allowed;
- the exact files vendored by this repository, if any;
- the required acknowledgement text; and
- a SHA-256 digest for every vendored or cached scientific file.

The dataset registry remains the source of truth for individual entries. If a
license or redistribution term is missing or unclear, the product may be
registered as a capability gap, but its bytes must not be redistributed and
it must not become executable evidence.

Repository users remain responsible for complying with each upstream data
provider's terms when downloading data at runtime.

## Union3 / UNITY1.5 22-node distance product

- Producer: Union3 collaboration; Rubin et al.,
  [arXiv `2311.12098v4`](https://arxiv.org/abs/2311.12098v4).
- Canonical release: [`rubind/union3_release` release `v1.0`](https://github.com/rubind/union3_release/tree/v1.0), commit
  `7f805c9cc4e7643f0392faad03a275094501f8a2`.
- Upstream license: [MIT](https://github.com/rubind/union3_release/blob/v1.0/LICENSE),
  as published in the canonical release repository.
- Exact text-format mirror used for the registered workflow:
  [`CobayaSampler/sn_data`](https://github.com/CobayaSampler/sn_data/tree/261e3564f532964b83647ae88b3d2eb01a015257/Union3), commit
  `261e3564f532964b83647ae88b3d2eb01a015257`, directory `Union3/`.
- Redistribution: permitted under the canonical Union3 release's MIT terms;
  retain this acknowledgement and the upstream copyright/license notice.
- Vendored files:
  - `backend/data/union3/lcparam_full.txt` — SHA-256
    `a840fe71c606bda11b869dbfcacc21c0199a5dc393f3790d10a7b58de97deae7`;
  - `backend/data/union3/mag_covmat.txt` — SHA-256
    `64c79abd24bf5154bc1e38ad0c031e31dd6247cdcc5ca930829698169809a146`.
- Required acknowledgement: cite Rubin et al. (Union3) and identify the
  exact version, data hashes, and the intermediate Cobaya data mirror.

This registration covers only the two compressed 22-node files above. It
does not grant permission to redistribute the full paper, individual
supernova light curves, or unrelated contents of either repository.

## SDSS DR12 / MPA-JHU-derived Newton–SFR replay bundle

**Status: upstream licence, redistribution terms and acknowledgement text are
not recorded in this repository and are to be confirmed by the maintainer.**
This page requires those terms before scientific bytes are redistributed or
become executable evidence. That requirement is not yet met for this bundle;
the items marked "to be confirmed" below are open, not assumed.

- Producer of the bundle: a user-owned local study, "frozen local NewtonNet to
  SDSS coupling study, 2026-10-04" (`origin` in the bundle manifest). The
  bundle is a byte-for-byte subset of that delivery, imported for read-only
  replay (`backend/data/newton_sfr/ATTRIBUTION.md`).
- Upstream observational sources, as documented in the bundle:
  - SDSS DR12 legacy spectroscopy —
    [SDSS DR12](https://www.sdss3.org/dr12/);
  - MPA-JHU catalogue stellar masses and total SFR estimates —
    [MPA-JHU SFR methodology](https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html).
  Further literature references are listed in section 12 of
  `backend/data/newton_sfr/coupling/docs/FROZEN_PROTOCOL.md`.
- Upstream licence or data-use policy: **to be confirmed by the maintainer**,
  separately for SDSS DR12 and for the MPA-JHU value-added catalogue.
- Redistribution allowed: **to be confirmed by the maintainer** for the derived
  tables listed below.
- Required acknowledgement text: **to be confirmed by the maintainer**. The
  repository records only the two reference links above.
- Vendored files: `backend/data/newton_sfr/`, 67 files listed with SHA-256
  digests in `manifest.json`, plus the manifest itself (about 2.7 MB). The
  manifest's own SHA-256,
  `60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71`, is pinned
  in `backend/app/services/newton_sfr/provenance.py`.
  - Tables derived from the upstream catalogues (per-object values):
    - `coupling/data/coupling_features.parquet` — 2,003 target galaxies with
      SDSS identifiers, positions, redshifts, plate numbers, Petrosian
      photometry and MPA-JHU stellar-mass percentiles, plus derived features —
      SHA-256 `935dc2a1584bbb277486bed7c29b9f4d6775d0532d85ba90f8623f2d5d6e361c`;
    - `coupling/data/primary_pairs_with_tensors.parquet` — 2,224 directed
      target–neighbour pairs with separations, masses and tidal tensors —
      SHA-256 `ff5ac82c5ec9c364c86490c63785017b9905ac9f2b42c9bacb4ba9a593d3a9bd`;
    - `coupling/data/group_graph_edges.parquet` — 8,731 edges between SDSS
      object identifiers —
      SHA-256 `d154a4b86eec181c4b044297db4184296c035f818a960403513598c75b85e670`;
    - `coupling/data/training_labels_and_split.csv` — the catalogue total SFR
      estimate (`sfr_tot_p50`) and split for the 2,003 targets —
      SHA-256 `2c1d50717d2275b4f8c5f97af51423503aefa17e4f4cb80f1ecd3a37fd3b029b`;
    - `coupling/results/test_predictions.csv` — 292 test galaxies with the
      catalogue SFR and saved model predictions —
      SHA-256 `5ff7b4dfb23f9c6f9c68800a160797b53ca68c679f43a95414a59f4783b8f945`.
  - Material produced by the study itself: frozen model weights and
    configurations (`coupling/models/`, `physicsnet/`), analysis source
    (`coupling/src/`, `physicsnet/compact_model.py`), the frozen protocol and
    saved results (`coupling/docs/`, `coupling/results/*.json`). The manifest
    calls this material user-owned; whether it is released under the
    repository's Apache-2.0 licence or other terms is **to be confirmed by the
    maintainer**.
- Not redistributed: the original catalogue download, the sky selection, and
  the full 199,777-node catalogue from which the subset was prepared.

This bundle is not an entry in the cosmology dataset registry; its inventory is
the manifest above. Results computed from it are exploratory, with publication
readiness false (`docs/NEWTON_SFR.md`). If the upstream terms do not permit
redistribution of the derived tables, they must be removed from the repository
and obtained by each user from the upstream archives instead.

## Registry inventory: products without a recorded licence

Audit 2026-12-03. The dataset registry
(`backend/app/services/cosmology_likelihoods/registry`) is the source of truth
for sources, citations and SHA-256 pins, but this page records a licence and
redistribution statement only for the two bundles above. For every product in
the table below the **upstream licence or data-use policy, the redistribution
statement and the required acknowledgement text are not recorded in this
repository and are to be confirmed by the maintainer** against the official
source. Nothing in this table asserts that redistribution is or is not
permitted. Until an entry gains a full record above, the rule at the top of
this page is not met for it; entries with files under "Vendored in repository"
are the ones whose bytes this repository redistributes.

The table is generated from the registry (key, display name, execution level,
`source_url`, number of declared data products and how many carry a SHA-256
pin, and declared local paths relative to `backend/`). Regenerate it after a
registry change rather than editing rows by hand.

| Registry key | Product | Execution level | Official source | Data products (sha256-pinned) | Vendored in repository |
| --- | --- | --- | --- | --- | --- |
| `desi_dr1_bao` | DESI DR1 BAO | external_likelihood | https://data.desi.lbl.gov/doc/releases/dr1/vac/bao-cosmo-params/ | 3 (2) | no |
| `desi_dr2_bao` | DESI DR2 BAO | external_likelihood | https://arxiv.org/abs/2503.14738 | 3 (2) | no |
| `sdss_6df_bao` | 6dFGS + SDSS MGS low-z BAO | external_likelihood | https://arxiv.org/abs/1411.1074 | 1 (1) | `data/cosmology/sdss_6df_bao/sdss_MGS_prob.txt` |
| `eboss_dr16_rsd` | eBOSS DR16 + BOSS RSD f·σ8 (SDSS lineage) | external_likelihood | https://svn.sdss.org/public/data/eboss/DR16cosmo/tags/v1_0_1/ | 1 (1) | `data/cosmology/eboss_dr16_rsd/fsigma8.txt` |
| `eboss_dr16_lrg_fsbao` | eBOSS DR16 LRG FSBAO (D_M/r_s, D_H/r_s, fσ8) | external_likelihood | https://github.com/CobayaSampler/bao_data | 2 (2) | `data/cosmology/eboss_dr16_lrg_fsbao/cov.txt`<br>`data/cosmology/eboss_dr16_lrg_fsbao/mean.txt` |
| `eboss_dr16_qso_fsbao` | eBOSS DR16 QSO FSBAO (D_M/r_s, D_H/r_s, fσ8) | external_likelihood | https://github.com/CobayaSampler/bao_data | 2 (2) | `data/cosmology/eboss_dr16_qso_fsbao/cov.txt`<br>`data/cosmology/eboss_dr16_qso_fsbao/mean.txt` |
| `sdss_dr12_consensus_bao` | SDSS BOSS DR12 consensus BAO | external_likelihood | https://github.com/CobayaSampler/bao_data | 2 (2) | `data/cosmology/sdss_dr12_consensus_bao/cov.txt`<br>`data/cosmology/sdss_dr12_consensus_bao/mean.txt` |
| `eboss_dr16_elg_bao` | eBOSS DR16 ELG BAO (non-Gaussian D_V/r_d table) | external_likelihood | https://github.com/CobayaSampler/bao_data | 1 (1) | `data/cosmology/eboss_dr16_elg_bao/grid.txt` |
| `eboss_dr16_lyauto_bao` | eBOSS DR16 Lyα auto BAO (2D likelihood grid) | external_likelihood | https://github.com/CobayaSampler/bao_data | 1 (1) | `data/cosmology/eboss_dr16_lyauto_bao/grid.txt` |
| `eboss_dr16_lyxqso_bao` | eBOSS DR16 Lyα×QSO cross BAO (2D likelihood grid) | external_likelihood | https://github.com/CobayaSampler/bao_data | 1 (1) | `data/cosmology/eboss_dr16_lyxqso_bao/grid.txt` |
| `pantheon_plus` | Pantheon+ | context_only | https://github.com/PantheonPlusSH0ES/DataRelease/tree/c447f0fea703fcd0fff57de5000947b5ca81286b | 6 (1) | `data/pantheon_plus_2022/data.npz` |
| `des_sn5yr` | DES-SN 5YR | external_likelihood | https://zenodo.org/records/12720778 | 1 (1) | `data/des_sn5yr/data.npz` |
| `pantheon18` | Pantheon (2018) | external_likelihood | https://github.com/CobayaSampler/sn_data | 2 (2) | `data/cosmology/pantheon18/lcparam_full_long_zhel.txt`<br>`data/cosmology/pantheon18/sys_full_long.txt` |
| `union3` | Union3 / UNITY1.5 | external_likelihood | https://arxiv.org/abs/2311.12098v4 | 2 (2) | `data/union3/lcparam_full.txt`<br>`data/union3/mag_covmat.txt` |
| `planck2018_compressed` | Planck 2018 compressed distance priors | metadata_only | https://wiki.cosmos.esa.int/planck-legacy-archive/ | 2 (0) | no |
| `planck_2018_highl_TTTEEE_lite` | Planck 2018 high-l plik_lite TT/TE/EE | external_likelihood | https://arxiv.org/abs/1907.12875 | 6 (6) | no |
| `planck_2018_lowl_TT` | Planck 2018 low-l Commander TT | external_likelihood | https://arxiv.org/abs/1907.12875 | 5 (5) | no |
| `planck_2018_lowl_EE` | Planck 2018 low-l SimAll EE | external_likelihood | https://arxiv.org/abs/1907.12875 | 1 (1) | no |
| `planck_2018_lensing` | Planck 2018 CMB lensing (native) | external_likelihood | https://arxiv.org/abs/1807.06210 | 7 (7) | no |
| `act_dr6_lensing` | ACT DR6 CMB lensing | external_likelihood | https://lambda.gsfc.nasa.gov/product/act/actadv_dr6_lensing_lh_info.html | 7 (7) | `data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/binning_matrix_act.txt`<br>`data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/clkk_bandpowers_act.txt`<br>`data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/covmat_act.txt`<br>`data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/covmat_act_cmbmarg.txt`<br>`data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/like_corrs/cosmo2017_10K_acc3_lensedCls.dat`<br>`data/cobaya_packages/data/ACT_dr6_likelihood/v1.2/like_corrs/cosmo2017_10K_acc3_lenspotentialCls.dat` |
| `planck_pr4_lensing` | Planck PR4 (NPIPE) CMB lensing | external_likelihood | https://arxiv.org/abs/2206.07773 | 0 (0) | no |
| `kids1000_wl` | KiDS-1000 cosmic shear | external_likelihood | https://arxiv.org/abs/2007.15633 | 0 (0) | no |
| `des_y3_3x2pt` | DES Y3 3x2pt weak lensing + clustering | external_likelihood | https://des.ncsa.illinois.edu/releases/y3a2/Y3key-products | 0 (0) | no |
| `hsc_y1_cosmic_shear` | HSC Y1 cosmic shear | external_likelihood | https://arxiv.org/abs/1906.06041 | 0 (0) | no |
| `cosmic_chronometers` | Cosmic chronometers H(z) | external_likelihood | https://cluster.difa.unibo.it/astro/CC_data/ | 1 (1) | `data/cosmology/cosmic_chronometers/hz.txt` |
| `cosmic_chronometers_moresco20` | Cosmic chronometers H(z) — Moresco 2020 full covariance | external_likelihood | https://gitlab.com/mmoresco/CCcovariance | 4 (4) | `data/cosmology/cosmic_chronometers_moresco20/HzTable_MM_BC03.dat`<br>`data/cosmology/cosmic_chronometers_moresco20/cov.txt`<br>`data/cosmology/cosmic_chronometers_moresco20/data_MM20.dat`<br>`data/cosmology/cosmic_chronometers_moresco20/mean.txt` |
| `shoes_h0_riess22` | SH0ES H0 prior | ready | https://doi.org/10.3847/2041-8213/ac5c5b | 0 (0) | no |
| `trgb_h0_freedman19` | TRGB H0 prior (Freedman+ 2019) | ready | https://doi.org/10.3847/1538-4357/ab2f73 | 0 (0) | no |
| `cchp_h0_freedman24` | CCHP HST+JWST TRGB H0 prior (Freedman+ 2024) | ready | https://arxiv.org/abs/2408.06153 | 0 (0) | no |
| `h0licow_h0` | H0LiCOW H0 prior (Wong+ 2020) | ready | https://doi.org/10.1093/mnras/stz3094 | 0 (0) | no |
| `megamaser_h0_pesce20` | Megamaser Cosmology Project H0 (Pesce+ 2020) | ready | https://doi.org/10.3847/2041-8213/ab75f0 | 0 (0) | no |
| `bbn_ombh2_schoeneberg24` | BBN omega_b prior (Schöneberg 2024) | ready | https://arxiv.org/abs/2401.15054 | 0 (0) | no |
| `spt3g_cmb` | SPT-3G CMB damping-tail (Balkenhol+ 2023) | external_likelihood | https://pole.uchicago.edu/public/data/balkenhol22/ | 0 (0) | no |
| `spt_cluster_bocquet19` | SPT 2500 deg² SZ cluster cosmology (Bocquet+ 2019) | metadata_only | https://doi.org/10.3847/1538-4357/ab1f10 | 0 (0) | no |
