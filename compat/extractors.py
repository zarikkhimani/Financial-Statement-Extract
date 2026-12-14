"""Keep the original extractors import pointing to the packaged module."""

import sys

from financial_statement_extract import extractors

sys.modules[__name__] = extractors
