"""The default page of a DAG: its first drawing, and what a change of an input updates."""

from collections.abc import Iterable, Mapping
from inspect import Parameter
from typing import Any, Literal, Optional, Protocol, TypedDict, Union

import pytest
from meshed import DAG
from streamlit.testing.v1 import AppTest

from dagapp.utils import get_default_configs, get_root_values


class Point(TypedDict):
    x: int


class Sized(Protocol):
    def size(self): ...


def _two_paths_app():
    """``total`` depends on ``n`` by two paths, a short one and a long one."""
    from meshed import DAG
    from dagapp.base import dag_app

    def once(n: float = 1.0):
        return n

    def twice(once):
        return 2 * once

    def total(twice, once, n: float = 1.0, other: float = 0.0):
        return 100 * n + 10 * twice + once + other

    def apart(other: float = 0.0):
        return other

    dag_app([DAG([once, twice, total, apart])])


def _values(app, *names):
    assert not app.exception, app.exception
    return [app.number_input(key=name).value for name in names]


def test_a_change_updates_what_depends_on_it_in_order():
    app = AppTest.from_function(_two_paths_app, default_timeout=30).run()
    assert _values(app, "once", "twice", "total") == [1, 2, 121]
    app.number_input(key="n").set_value(3.0).run()
    assert _values(app, "once", "twice", "total") == [3, 6, 363]


def test_a_change_of_a_middle_value_leaves_the_others():
    app = AppTest.from_function(_two_paths_app, default_timeout=30).run()
    app.number_input(key="twice").set_value(5.0).run()
    assert _values(app, "n", "once", "twice", "total", "apart") == [1, 1, 5, 151, 0]


def _app_with_a(annotation, default, page_name):
    import inspect
    from meshed import DAG
    from dagapp import page_funcs
    from dagapp.base import dag_app

    def size(x=default, *, plus: float = 1.0) -> float:
        got.append(x)
        return len(x) + plus

    if default is inspect.Parameter.empty:
        size.__defaults__ = None
    size.__annotations__["x"] = annotation
    import streamlit as st

    got = st.session_state.setdefault("got", [])
    dag_app([DAG([size])], page_factory=getattr(page_funcs, page_name))


NO_DEFAULT = Parameter.empty
PAGES = ["SimplePageFunc", "StaticPageFunc"]


@pytest.mark.parametrize("page_name", PAGES)
@pytest.mark.parametrize(
    "annotation, default, value",
    [
        (str, NO_DEFAULT, ""),
        ("str", NO_DEFAULT, ""),
        (Optional[str], NO_DEFAULT, ""),
        (list, NO_DEFAULT, []),
        (list[int], [1, 2], [1, 2]),
        (list[str], ["1", "b"], ["1", "b"]),
        (Iterable[int], NO_DEFAULT, [0, 0, 0, 0]),
        (list, ["a, b", "c"], ["a, b", "c"]),
        (list, [True, None, [1, 2]], [True, None, [1, 2]]),
        (dict, NO_DEFAULT, {}),
        (dict[str, int], {"a": 1, "b": 2}, {"a": 1, "b": 2}),
    ],
)
def test_an_input_keeps_its_value_when_another_one_changes(
    annotation, default, value, page_name
):
    args = (annotation, default, page_name)
    app = AppTest.from_function(_app_with_a, args=args, default_timeout=30).run()
    assert not app.exception, app.exception
    app.number_input(key="plus").set_value(3.0).run()
    assert not app.exception, app.exception
    assert app.session_state["got"][-1] == value
    assert app.session_state["size"] == len(value) + 3


@pytest.mark.parametrize("page_name", PAGES)
def test_what_is_typed_in_a_list_or_a_dict_reaches_the_function(page_name):
    def run(*args):
        args = (*args, page_name)
        return AppTest.from_function(_app_with_a, args=args, default_timeout=30).run()

    app = run(list, NO_DEFAULT)
    app.text_input(key="x").set_value("1, 2.5, a").run()
    assert not app.exception and [1, 2.5, "a"] in app.session_state["got"]
    app = run(dict, {"a": 1, "b": 2})
    app.number_input(key="x_b").set_value(5).run()
    assert not app.exception and {"a": 1, "b": 5} in app.session_state["got"]


@pytest.mark.parametrize(
    "annotation, value, arg_type",
    [
        (str, "", "text"),
        (Optional[str], "", "text"),
        (Literal["a", "b"], "", "text"),
        (list[int], [], "list"),
        (dict[str, int], {}, "dict"),
        (Iterable[int], [0, 0, 0, 0], "list"),
        (Iterable[str], [], "list"),
        (Mapping[str, float], {}, "dict"),
        (Union[None, str, int], "", "text"),
        (Any, 0.0, "num"),
        (Point, 0.0, "num"),
        (tuple, 0.0, "num"),
        ("Unknown", 0.0, "num"),
        (Sized, 0.0, "num"),
    ],
)
def test_every_annotation_has_a_first_value_and_an_input(annotation, value, arg_type):
    def func(x): ...

    func.__annotations__ = {"x": annotation}
    dag = DAG([func])
    assert get_root_values(dag) == {"x": value}
    assert get_default_configs([dag]) == [{"arg_types": {"x": arg_type}}]


@pytest.mark.parametrize("text", ["a,b,c", "1, 2"])
@pytest.mark.parametrize("annotation", [list, Iterable[str], Optional[list]])
def test_a_computed_text_is_not_read_as_a_list(text, annotation):
    def page(text, annotation):
        import streamlit as st
        from meshed import DAG
        from dagapp.base import dag_app
        from dagapp.page_funcs import StaticPageFunc

        got = st.session_state.setdefault("got", [])

        def words(raw: str = text):
            return raw

        def n(words, k: float = 1.0):
            got.append(words)
            return len(words) * k

        n.__annotations__["words"] = annotation
        dag_app([DAG([words, n])], page_factory=StaticPageFunc)

    app = AppTest.from_function(page, args=(text, annotation), default_timeout=30)
    app.run().number_input(key="k").set_value(2.0).run()
    assert not app.exception, app.exception
    assert app.session_state["got"][-1] == text


def test_a_computed_dict_reaches_the_next_function():
    def page():
        from meshed import DAG
        from dagapp.base import dag_app
        from dagapp.page_funcs import StaticPageFunc

        def counts(a: int = 1):
            return {"x": a, "y": 2}

        def total(counts: dict, k: int = 1):
            return sum(counts.values()) * k

        dag_app([DAG([counts, total])], page_factory=StaticPageFunc)

    app = AppTest.from_function(page, default_timeout=30).run()
    app.number_input(key="a").set_value(5).run()
    assert not app.exception, app.exception
    assert app.session_state["total"] == 7
    assert app.session_state["counts_x"] == 5


@pytest.mark.parametrize("page_name", PAGES)
def test_the_input_type_of_the_config_decides_how_a_value_is_read(page_name):
    def page(page_name):
        import streamlit as st
        from meshed import DAG
        from dagapp import page_funcs
        from dagapp.base import dag_app

        got = st.session_state.setdefault("got", [])

        def f(items=(1, 2), weights={"a": 1}, word: list = "a, b", k=1):  # noqa: B006
            got.append((items, weights, word))
            return k

        arg_types = dict(items="list", weights="dict", word="text", k="num")
        page_factory = getattr(page_funcs, page_name)
        dag_app([DAG([f])], page_factory, [{"arg_types": arg_types}])

    app = AppTest.from_function(page, args=(page_name,), default_timeout=30).run()
    app.number_input(key="k").set_value(2).run()
    assert not app.exception, app.exception
    assert app.session_state["got"][-1] == ((1, 2), {"a": 1}, "a, b")
    app.number_input(key="weights_a").set_value(7)
    app.text_input(key="items").set_value("3, 4.5, True").run()
    assert not app.exception, app.exception
    assert ((3, 4.5, True), {"a": 7}, "a, b") in app.session_state["got"]


def test_a_function_that_changes_a_list_does_not_change_the_first_value():
    def f(x: list): ...
    def g(x=[1]): ...  # noqa: B006

    for func, first in ((f, []), (g, [1])):
        get_root_values(DAG([func]))["x"].append(5)
        assert get_root_values(DAG([func]))["x"] == first


@pytest.mark.parametrize("page_name", PAGES)
def test_a_range_slider_gives_its_two_ends(page_name):
    def page(page_name):
        from meshed import DAG
        from dagapp import page_funcs
        from dagapp.base import dag_app

        def width(x=(20, 80), k=1):
            return (x[1] - x[0]) * k

        config = dict(arg_types=dict(x="slider", k="num"), ranges=dict(x=(0, 100)))
        dag_app([DAG([width])], getattr(page_funcs, page_name), [config])

    app = AppTest.from_function(page, args=(page_name,), default_timeout=30).run()
    app.number_input(key="k").set_value(2).run()
    assert not app.exception, app.exception
    assert app.session_state["width"] == 120
    app.slider(key="x").set_value((0, 50)).run()
    assert not app.exception, app.exception
    assert app.session_state["width"] == 100


def test_a_computed_dict_is_not_the_input_of_another_page():
    def page():
        from meshed import DAG
        from dagapp.base import dag_app
        from dagapp.page_funcs import StaticPageFunc

        def total(a: int = 1):
            return {"x": a}

        def twice(total: float = 3.0):
            return 2 * total

        dag_app([DAG([total]), DAG([twice])], page_factory=StaticPageFunc)

    app = AppTest.from_function(page, default_timeout=30).run()
    app.number_input(key="a").set_value(5).run()
    app.sidebar.radio[0].set_value("Twice Calculator").run()
    assert not app.exception, app.exception
    assert app.number_input(key="total").value == 3


def test_a_text_for_an_iterable_is_read_as_a_list_on_a_static_page():
    def page():
        import typing
        from meshed import DAG
        from dagapp.base import dag_app
        from dagapp.page_funcs import StaticPageFunc

        def size(x: typing.Iterable[int] = "1,0,1", k: int = 1):
            return len(x) * k

        dag_app([DAG([size])], page_factory=StaticPageFunc)

    app = AppTest.from_function(page, default_timeout=30).run()
    app.number_input(key="k").set_value(2).run()
    assert not app.exception, app.exception
    assert app.session_state["size"] == 6


@pytest.mark.parametrize(
    "held", [{"x": [5, 6, 7]}, {"x": {"b": 1, "c": 2, "d": 3}}, {}]
)
@pytest.mark.parametrize("default", [[1, 2, 3], {"a": 1, "b": 2, "c": 3}])
def test_a_page_of_ones_own_may_hold_the_values_themselves(held, default):
    def page(held, default):
        import streamlit as st
        from meshed import DAG
        from dagapp.utils import get_funcs, reload_nodes, update_nodes

        def size(x=default, k=2):
            return len(x) * k

        size.__annotations__["x"] = type(default)
        dag = DAG([size])
        st.session_state.update(held)
        reload_nodes(dag, get_funcs(dag))
        st.session_state["reloaded"] = st.session_state["size"]
        st.session_state["k"] = 3
        update_nodes(dag, "k", get_funcs(dag))

    app = AppTest.from_function(page, args=(held, default), default_timeout=30).run()
    assert not app.exception, app.exception
    assert (app.session_state["reloaded"], app.session_state["size"]) == (6, 9)


def test_what_is_typed_in_a_tuple_keeps_its_type():
    from collections import namedtuple
    from functools import partial
    from unittest.mock import patch

    from dagapp import utils

    Pair = namedtuple("Pair", "a b")
    with patch.object(utils.st, "session_state", {"x": "2, b"}):
        read = partial(utils._read_list, "x")
        assert read((1, "a"), tuple[int, str]) == (2, "b")
        assert read(Pair(1, "a"), None) == Pair(2, "b")
        assert read([1], list[int]) == [2, "b"]
        assert read((), tuple[str, ...]) == ("2", "b")
    with patch.object(utils.st, "session_state", {"x": "f(x), [b] (c)"}):
        assert read(["a"], list) == ["f(x)", "[b] (c)"]
    with patch.object(utils.st, "session_state", {"x": "[3, 4]"}):
        assert (read([1], list), read([3, 4], list)) == ([3, 4], [3, 4])


def test_a_dict_that_a_page_of_ones_own_holds_wins_over_inputs_named_like_its_items():
    def page():
        import streamlit as st
        from meshed import DAG
        from dagapp.utils import get_funcs, reload_nodes

        def total(x: dict = {"a": 1, "b": 2}):  # noqa: B006
            return sum(x.values())

        percents = {k: st.number_input(k, value=50, key=f"x_{k}") for k in "ab"}
        st.session_state["x"] = {k: v / 100 for k, v in percents.items()}
        dag = DAG([total])
        reload_nodes(dag, get_funcs(dag))

    app = AppTest.from_function(page, default_timeout=30).run()
    assert not app.exception, app.exception
    assert app.session_state["total"] == 1


@pytest.mark.parametrize("has_default", [False, True])
def test_counts_of_a_static_page_of_ones_own_are_read_from_their_inputs(has_default):
    def page(has_default):
        import typing
        import streamlit as st
        from meshed import DAG
        from dagapp.utils import get_funcs, get_nodes, update_static_nodes

        def total(m: typing.Mapping[str, int]):
            return sum(m.values())

        if has_default:
            total.__defaults__ = (None,)
        for key in ("tp", "fn", "fp", "tn"):
            st.number_input(key, value=6, key=f"m_{key}")
        dag = DAG([total])
        update_static_nodes(dag, get_nodes(dag), get_funcs(dag), st.container())

    app = AppTest.from_function(page, args=(has_default,), default_timeout=30).run()
    assert not app.exception, app.exception
    assert app.session_state["total"] == 24
