from orders import checkout

def test_discount():
    assert checkout(55, 0) == 0
    assert checkout(55, 8) == 6

test_discount()
