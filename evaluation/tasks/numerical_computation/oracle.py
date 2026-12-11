import math


def score(data):
    products = []
    for index in range(len(data["left"])):
        products.append(data["left"][index] * data["right"][index])
    return math.fsum(products)
