"""Keep the original excel_writer import pointing to the packaged module."""

import sys

from financial_statement_extract import excel_writer

sys.modules[__name__] = excel_writer
