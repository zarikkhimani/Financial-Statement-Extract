"""Keep the original structure import pointing to the packaged module."""

import sys

from financial_statement_extract import structure

sys.modules[__name__] = structure
