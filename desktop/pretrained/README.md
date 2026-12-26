# Trained NinaPro DB2 source packages

These five packages were fitted from the original NinaPro DB2 MAT files using
`scripts/train_db2_four_channel.py`. They support four measured channels and the
five gesture classes documented in `scripts/DB2_FOUR_CHANNEL.md`.

The packages include source-training provenance, checksums and adaptation
statistics or bounded feature pools. They contain no personal BITalino recordings,
participant-specific models or rest references. Reference weights supplied for
regression testing are separate and are not used in this catalog.

`desktop/pretrained.json` is the portable build catalog. Override it with
`MYOCONTROL_PRETRAINED_CONFIG` to package a separately reproduced training run.
Keep package bytes unchanged: internal checksums validate their contents.

Training data and usage information: https://ninapro.hevs.ch/instructions/DB2.html.
Numerical results and limitations are
reported in `experiments/db2_four_channel/REPORT.md`; the models are experimental.
