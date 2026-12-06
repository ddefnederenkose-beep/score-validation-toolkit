#!/usr/bin/env python3
"""Download daily prices from Yahoo Finance into data/prices/ (standard library only).

Thin wrapper around ``score_validation.data.yahoo_chart`` so it runs without installing the
package, e.g. from launchd/cron with the system python3:

    python3 scripts/fetch_prices.py --root /path/to/project --range 5y
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from score_validation.data.yahoo_chart import main

if __name__ == "__main__":
    sys.exit(main())
