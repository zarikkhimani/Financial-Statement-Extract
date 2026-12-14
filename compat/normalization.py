"""Keep the original normalization import pointing to the packaged module."""

import sys

from financial_statement_extract import normalization

sys.modules[__name__] = normalization
