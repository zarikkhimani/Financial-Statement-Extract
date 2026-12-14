"""Keep the original pipeline import pointing to the packaged module."""

import sys

from financial_statement_extract import pipeline

sys.modules[__name__] = pipeline
