# The first NNUE is trained with `bullet`

The engine itself is written from scratch, but its first networks are trained with the MIT-licensed `bullet` trainer (Rust + CUDA) instead of a self-written trainer. A network is only data (positions and labels in, weights out), so using an existing trainer does not compromise the from-scratch engine, and `bullet` fits an 8 GB GPU where `nnue-pytorch` (GPL-3.0, 16 GB RAM, 8 GB VRAM "tight", 800 GB of data) does not.

## Considered Options

- **Own PyTorch trainer**: kept as a later option if `bullet` limits an experiment.
- **`nnue-pytorch`**: reference only, not used.
