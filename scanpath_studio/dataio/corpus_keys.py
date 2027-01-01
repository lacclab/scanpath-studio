"""Public corpora, in library order. Keep this list importable without pandas."""

from __future__ import annotations

# Each key names a module with a PublicCorpus named in uppercase and a loader
# named load_<key>. The package and the API reference use the same exports.
PUBLIC_CORPUS_KEYS = ("potec", "onestop", "meco")
LOADER_MODULES = {f"load_{key}": f"dataio.{key}" for key in PUBLIC_CORPUS_KEYS}
