import pytest

from offline.player_labels import prepare_labels


def row(key, name):
    return {'player_id': key, 'player_display_name': name}


A, B = '00-9999991', '00-9999992'


def test_labels_exact_key_shared_names_and_replay():
    keys = [(A, 'one'), (B, 'two')]
    name = "D'Example-Smith Jr."
    rows = [row(A, name), row(B, name), row(A, name), row('other', name)]
    labels = prepare_labels(keys, rows, {})
    assert labels == {'one': name, 'two': name}
    assert prepare_labels(keys, rows, labels) == {}


@pytest.mark.parametrize('keys,rows,existing', [
    ([(A, 'one')], [row(B, 'Wrong')], {}),
    ([(A, 'one')], [row(A, ' ')], {}),
    ([(A, 'one')], [row(A, 'One'), row(A, 'Two')], {}),
    ([(A, 'one')], [row(A, 'One')], {'one': 'Two'}),
    ([(A, 'one'), (A, 'two')], [row(A, 'One')], {}),
    ([(A, 'one'), (B, 'one')], [row(A, 'One'), row(B, 'One')], {}),
])
def test_unresolved_labels_stop(keys, rows, existing):
    with pytest.raises(ValueError):
        prepare_labels(keys, rows, existing)
