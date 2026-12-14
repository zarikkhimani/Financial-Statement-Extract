"""Keep the original config import pointing to the packaged module."""

import sys

from financial_statement_extract import config

sys.modules[__name__] = config
