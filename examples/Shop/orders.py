from parcel import fee

def estimate(subtotal):
    return fee(subtotal)

def checkout(subtotal, credit):
    return fee(subtotal - credit)

def partner(rule, subtotal):
    return rule(subtotal)
