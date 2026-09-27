"""Explore data/measurements.csv. Press Run (or Ctrl+Enter) to run this file."""

import matplotlib.pyplot as plt
import pandas as pd

df = pd.read_csv("data/measurements.csv")
print(df.describe())

df.plot(x="day", y="temperature", marker="o", title="Temperature by day")
plt.show()
