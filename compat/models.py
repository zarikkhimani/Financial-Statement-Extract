"""Keep the original models import pointing to the packaged module."""

import sys

from financial_statement_extract import models

sys.modules[__name__] = models
