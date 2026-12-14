"""Keep the original path_policy import pointing to the packaged module."""

import sys

from financial_statement_extract import path_policy

sys.modules[__name__] = path_policy
