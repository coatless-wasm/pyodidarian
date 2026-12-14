# Load and summarize the sales data

import pandas as pd

sales = pd.read_csv("data/sales.csv", parse_dates=["date"])

# Revenue by region
by_region = (
    sales.groupby("region")[["units", "revenue"]].sum().sort_values("revenue", ascending=False)
)

# Revenue by product
by_product = sales.groupby("product")[["units", "revenue"]].sum()

print(by_region)
print(by_product)
