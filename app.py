"""Keep the original app import pointing to the packaged module."""

import sys

from financial_statement_extract import app

if __name__ == "__main__":
    app.main()
else:
    sys.modules[__name__] = app
