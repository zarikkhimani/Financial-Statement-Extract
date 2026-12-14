"""Keep the original statements import pointing to the packaged module."""

import sys

from financial_statement_extract import statements

sys.modules[__name__] = statements
