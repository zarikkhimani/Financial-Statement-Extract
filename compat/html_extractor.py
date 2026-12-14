"""Keep the original html_extractor import pointing to the packaged module."""

import sys

from financial_statement_extract import html_extractor

sys.modules[__name__] = html_extractor
