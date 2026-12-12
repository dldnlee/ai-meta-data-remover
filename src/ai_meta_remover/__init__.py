"""Remove AI-generation metadata from images."""

from .core import MetadataError, Item, Options, Result, clean_bytes, sniff_format

__all__ = ["MetadataError", "Item", "Options", "Result", "clean_bytes", "sniff_format"]
__version__ = "0.1.0"
