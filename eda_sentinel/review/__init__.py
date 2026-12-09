"""Versioned Review Data Contract and offline reference report generation.

The Core Engine remains the only source of authorization verdicts.  The
builder in this package assembles a read-only presentation document; the
renderer embeds that document into a self-contained HTML file.
"""

from .builder import ReviewError, build_review
from .contract import REVIEW_SCHEMA, ReviewContractError, validate_review
from .render import render_html

__all__ = ["REVIEW_SCHEMA", "ReviewContractError", "ReviewError", "build_review",
           "render_html", "validate_review"]
