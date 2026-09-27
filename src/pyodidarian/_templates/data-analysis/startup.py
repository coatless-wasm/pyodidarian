"""Runs once after the files are in place, before anything else: part of the environment."""

import pandas as pd

pd.set_option("display.width", 100)
print(f"pandas {pd.__version__} is ready. Open analysis.py and press Run.")
