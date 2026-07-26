"""Allow `python -m shelfscan`."""

import sys

from .cli import main

sys.exit(main())
