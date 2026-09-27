"""numpy is served from this site, not a CDN: the page works with the network off."""

import numpy as np

x = np.linspace(0, 1, 5)
print("x =", x)
print("mean =", x.mean())
