from app import api_queue

def test_guest_queue_name_is_stable():
    assert api_queue._queue_username('player_abcde123', None) == 'Guest ABCDE'

def test_supplied_queue_name_wins():
    assert api_queue._queue_username('player_abcde123', 'Alice') == 'Alice'

def test_queue_types_are_explicit():
    assert api_queue.QUEUE_TYPES == {'ranked', 'casual_random', 'casual_choice'}
