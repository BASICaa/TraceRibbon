from loyalty import bonus

def offer(total):
    return bonus(total)

def receipt(total, discount):
    return bonus(total - discount)

def kiosk(rule, total):
    return rule(total)
