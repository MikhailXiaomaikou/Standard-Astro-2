# Frozen NewtonNet / SDSS replay bundle

This is a read-only, byte-for-byte subset of the user's existing local research
delivery, imported into Standard Astro 2 for reproducible inference, not training.
The original projects and their weights remain unchanged.

- `coupling/`: artifacts from `newton-sfr-coupling`, experiment dated 2026-10-04.
- `physicsnet/`: `newtonnet-review/physicsnet-training`, the seed-427 compact
  14-parameter power-law network and its original source/checkpoint manifest.
- Observational source: SDSS DR12 legacy spectroscopy and MPA-JHU catalogue
  stellar masses and total SFR estimates; the prepared subset contains 2,003
  targets, 2,224 directed primary pairs, and the original 8,731 graph edges.
- The original catalogue acquisition, sky selection, and full 199,777-node
  catalogue are not repeated or bundled. The full saved edge set is sufficient
  to verify connected components for all participating feature/pair nodes.
- Historical labels were exposed during earlier research. This remains a
  post-primary exploratory internal grouped test, not independent confirmation.
- The compact network adds explicit power-law, symmetry, central-force and
  pair-superposition assumptions. It is not the earlier unrestricted MLP.
- `coupling/docs/FROZEN_PROTOCOL.md` preserves the full scientific protocol,
  feature definitions, physical units, and original references.
- Original source files are retained unedited, including historical training
  code for provenance. The SA2 runner invokes only frozen inference functions,
  the original gravity forward pass, autograd derivatives and bootstrap.

`manifest.json` records a SHA-256 for every bundled file. Its own digest is
pinned in the replay service source. The original manifests are also checked
for every referenced file present in this minimal bundle. The integration does
not claim that unbundled original catalogue files were re-audited.

References: [SDSS DR12](https://www.sdss3.org/dr12/),
[MPA-JHU SFR methodology](https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html).
