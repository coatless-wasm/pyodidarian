"""numpy and tabulate are served from this site: it works with the network off."""

import numpy as np
from tabulate import tabulate

rows = [(n, n**2, float(np.sqrt(n))) for n in range(1, 6)]
print(tabulate(rows, headers=["n", "n²", "√n"], floatfmt=".3f"))
