# Plot revenue by region

import matplotlib.pyplot as plt
import pandas as pd

sales = pd.read_csv("data/sales.csv")
revenue = sales.groupby("region")["revenue"].sum().sort_values()

fig, ax = plt.subplots(figsize=(7, 4.2), layout="constrained")
bars = ax.barh(revenue.index, revenue, color="#306998")
ax.bar_label(bars, fmt="${:,.0f}", padding=4)
ax.xaxis.set_major_formatter("${x:,.0f}")
ax.margins(x=0.12)
ax.spines[["top", "right"]].set_visible(False)
ax.set_title("Revenue by Region", loc="left")
plt.show()
