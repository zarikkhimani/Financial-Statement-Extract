"""Keep the original audit import pointing to the packaged module."""

import sys

from financial_statement_extract import audit

sys.modules[__name__] = audit
