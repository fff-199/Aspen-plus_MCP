"""Static knowledge catalog, component lookup, local XML/Help indexers, and dead-end guard."""
from .indexer import build_local_help_index, build_local_schema_index
from .service import CatalogService

__all__ = ["CatalogService", "build_local_help_index", "build_local_schema_index"]
