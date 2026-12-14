"""Keep the original mapper import pointing to the packaged module."""

import sys

from financial_statement_extract import mapper

sys.modules[__name__] = mapper
