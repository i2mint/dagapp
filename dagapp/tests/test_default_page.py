"""The default page of a DAG: its first drawing, and what a change of an input updates."""

from collections.abc import Iterable, Mapping
from inspect import Parameter
from typing import Any, Literal, Optional, TypedDict, Union

import pytest
from meshed import DAG
from streamlit.testing.v1 import AppTest

from dagapp.utils import get_default_configs, get_root_values


class Point(TypedDict):
    x: int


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
        (Iterable[int], "0,0,0,0", "list"),
        (Iterable[str], [], "list"),
        (Mapping[str, float], {}, "dict"),
        (Union[None, str, int], "", "text"),
        (Any, 0.0, "num"),
        (Point, 0.0, "num"),
        (tuple, 0.0, "num"),
        ("Unknown", 0.0, "num"),
    ],
)
def test_every_annotation_has_a_first_value_and_an_input(annotation, value, arg_type):
    def func(x): ...

    func.__annotations__ = {"x": annotation}
    dag = DAG([func])
    assert get_root_values(dag) == {"x": value}
    assert get_default_configs([dag]) == [{"arg_types": {"x": arg_type}}]
