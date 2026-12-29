# Datasets, venvs and build output live outside OneDrive

The source tree lives in a OneDrive-synced folder, but anything large or churny does not: datasets, trained networks, the Python virtual environment, downloaded tools and Cargo build output live under `C:\data\tacktixs` (or an equivalent path set by environment variable). Training data can run to hundreds of GB, and OneDrive syncing build trees and datasets would be slow and can corrupt in-flight files.

## Consequences

Cargo's `target` directory is redirected outside the repo. Scripts take data paths from configuration or environment, never hard-coded repo-relative paths.
