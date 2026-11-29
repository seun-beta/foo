from foo_coworkers.security.screen import withheld


def test_withheld_names_the_items_the_screen_replaced() -> None:
    first, second, third = object(), object(), object()
    assert withheld(["a", "b", "c"], [first, second, third], [first, object(), third]) == ["b"]
