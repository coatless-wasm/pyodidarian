"""The page's colours, fonts, logo and favicon come from _brand.yml."""

cars = {"compact": 34, "sedan": 30, "SUV": 24, "pickup": 19}
for kind, mpg in sorted(cars.items(), key=lambda item: -item[1]):
    print(f"{kind:>8} {'#' * mpg} {mpg} mpg")
