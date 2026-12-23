"""Utils"""

from copy import copy

import numpy as np
import pandas as pd
import streamlit as st
from collections.abc import Hashable, Mapping, Iterable
from meshed.itools import successors
from lined import iterize

import inspect
import re
from functools import partial
from inspect import Parameter
from types import UnionType
from typing import Literal, Union, get_args as get_type_args, get_origin

try:
    from i2 import is_not_set
except ImportError:  # older i2: same sentinel, not exported from the root yet
    from i2.deco import NotSet as _NotSet

    def is_not_set(x) -> bool:
        """Return True iff ``x`` is ``i2``'s ``NotSet`` sentinel."""
        return x is _NotSet


def _has_default(param: Parameter) -> bool:
    """True iff ``param`` has a real default (``i2``'s ``NotSet`` doesn't count).

    >>> from i2.deco import NotSet
    >>> [_has_default(Parameter('x', Parameter.KEYWORD_ONLY, default=d))
    ...  for d in (None, 0, NotSet, Parameter.empty)]
    [True, True, False, False]
    """
    return param.default is not Parameter.empty and not is_not_set(param.default)


DFLT_VALS = {
    int: 0,
    float: 0.0,
    Iterable[int]: [0, 0, 0, 0],
    Mapping[str, int]: dict(tp=0, fn=0, fp=0, tn=0),
    bool: False,
    str: "",
    list: [],
    dict: {},
}

DFLT_ANNOT_ARGTYPE_MAP = {
    int: "num",
    float: "num",
    str: "text",
    bool: "bool",
    list: "list",
    dict: "dict",
}


def _plain_type(annotation):
    """The type to choose an input by, for annotations that aren't plain types.

    >>> from typing import Optional
    >>> [_plain_type(a).__name__ for a in (list[int], Optional[str], Literal["a"], "int")]
    ['list', 'str', 'str', 'int']
    >>> _plain_type(Iterable[str]), _plain_type(Mapping)
    (<class 'list'>, <class 'dict'>)
    """
    if isinstance(annotation, str):  # from __future__ import annotations
        types = {type_.__name__: type_ for type_ in DFLT_ANNOT_ARGTYPE_MAP}
        return types.get(annotation, annotation)
    origin = get_origin(annotation)
    if origin in (Union, UnionType):
        types = [t for t in get_type_args(annotation) if t is not type(None)]
        return _plain_type(types[0])
    if origin is Literal:
        return type(get_type_args(annotation)[0])
    type_ = origin or annotation
    if isinstance(type_, type) and inspect.isabstract(type_):  # Iterable, Mapping...
        plain = dict if issubclass(type_, Mapping) else list
        try:
            return plain if issubclass(plain, type_) else type_
        except TypeError:  # a Protocol that isn't made for this check
            return type_
    return type_


def _for_annotation(table, annotation, default):
    """The value of ``table`` for ``annotation``, or for its plain type, or ``default``"""
    if isinstance(annotation, Hashable) and annotation in table:
        return table[annotation]
    return table.get(_plain_type(annotation), default)


ARG_TYPE_WIDGET_MAP = {
    "num": st.number_input,
    "slider": st.slider,
    "double_slider": st.expander,
    "text": st.text_input,
    "list": st.text_input,
    "dict": st.expander,
}


# ------------------------------------ VECTORIZATION  ------------------------------------


def get_vec_input(node):
    """
    Returns a vectorized input defined by a double slider
    """
    return np.linspace(
        start=int(st.session_state[f"{node}_values"][0]),
        stop=int(st.session_state[f"{node}_values"][1]),
        num=int(st.session_state[f"{node}_num"]),
        endpoint=True,
    )


def get_args(dag, node, funcs):
    """
    Returns the arguments for a vectorized FuncNode
    """
    args = list()
    for arg in list(funcs[node].sig.names):
        if arg in dag.roots:
            vec_input = get_vec_input(arg)
            if arg in funcs[node].sig.annotations:
                arg_type = str(funcs[node].sig.annotations[arg])
                if arg_type == "int":
                    args.append(list(vec_input.astype(int)))
                else:
                    args.append(list(vec_input))
            else:
                args.append(list(vec_input))
        else:
            args.append(st.session_state[arg])
    return args


def display_vec_node(node, funcs, args):
    """
    Displays a non-root-node for vectorized input
    """
    func = iterize(funcs[node].func)
    val = list(func(*args))
    st.session_state[node] = val
    st.write(f"{node}: ")
    st.write(pd.DataFrame(st.session_state[node]))


def mk_double_slider(node, st_kwargs, col):
    """
    Create a double slider for a given node
    """
    with col:
        with st.expander(node):
            st.slider(
                "vectorization range",
                min_value=0,
                max_value=100,
                value=(10, 90),
                key=f"{node}_values",
                **st_kwargs,
            )
            st.number_input(
                "num values", min_value=1, value=5, key=f"{node}_num", **st_kwargs
            )
            st.write(pd.DataFrame(get_vec_input(node)).transpose())


def vector_factory(dag, nodes, funcs, col):
    """
    Displays the root nodes of a vectorized DAG as double sliders
    """
    with col:
        for node in dag.sig.names:
            st_kwargs = dict(
                on_change=update_vec_nodes,
                args=(dag, nodes, funcs, col),
            )
            mk_double_slider(node, st_kwargs, col)


def update_vec_nodes(dag, nodes, funcs, col):
    """
    Update non root-nodes for vectorized DAG factory
    """
    with col:
        for node in [node for node in nodes if node not in dag.roots]:
            args = get_args(dag, node, funcs)
            if len(set(map(len, [arg for arg in args]))) == 1:
                display_vec_node(node, funcs, args)
            else:
                break


# ------------------------------------ STATIC NODES ------------------------------------


def get_kwargs(node, funcs):
    """
    Get keyword arguments for a FuncNode
    """
    kwargs = dict()
    for arg in list(funcs[node].sig.names):
        if arg in funcs[node].sig.annotations:
            arg_type = str(funcs[node].sig.annotations[arg])
        else:
            arg_type = str(float)
        if "typing.Iterable" in arg_type:
            kwargs[arg] = [int(num) for num in st.session_state[arg].split(",")]
        elif "typing.Mapping" in arg_type:
            kwargs[arg] = dict(
                tp=st.session_state[f"{arg}_tp"],
                fn=st.session_state[f"{arg}_fn"],
                fp=st.session_state[f"{arg}_fp"],
                tn=st.session_state[f"{arg}_tn"],
            )
        else:
            kwargs[arg] = st.session_state[arg]
    return kwargs


def update_static_nodes(dag, nodes, funcs, col):
    """
    Updates the non-root nodes for a static DAG factory
    """
    _update_static_nodes(dag, nodes, funcs, col, _default_readers(dag, is_static=True))


def _update_static_nodes(dag, nodes, funcs, col, readers):
    computed = {}  # (a dict isn't put in the session: another page may have its name)
    with col:
        for node in [node for node in nodes if node not in dag.roots]:
            names = funcs[node].sig.names
            val = funcs[node].func(
                **{
                    name: computed[name]
                    if name in computed
                    else _value_of(name, readers)
                    for name in names
                }
            )
            computed[node] = val
            if isinstance(val, dict):
                with st.expander(node):
                    for key in val.keys():
                        st.session_state[f"{node}_{key}"] = val[key]
                        st.write(f"{key}: {val[key]}")
            else:
                st.session_state[node] = val
                st.write(f"{node}: {st.session_state[node]}")


def static_factory(dag, nodes, funcs, values, arg_types, ranges, col):
    """
    Displays the root nodes of a dag
    """
    readers = _input_readers(dag, values, arg_types, is_static=True)
    with col:
        for node in dag.sig.names:
            st_kwargs = dict(
                value=_first_input(values[node], arg_types.get(node)),
                on_change=_update_static_nodes,
                args=(dag, nodes, funcs, col, readers),
                key=node,
            )
            display_node(node, arg_types, ranges, values, st_kwargs)


# ------------------------------------ INTERMEDIATE NODES ------------------------------------


def display_node(node, arg_types, ranges, values, st_kwargs):
    """
    Displays the given node based on the argument type
    """
    if node in arg_types:
        if arg_types[node] == "dict":
            with ARG_TYPE_WIDGET_MAP["dict"](node):
                for condition in values[node].keys():
                    st_kwargs["value"] = values[node][condition]
                    st_kwargs["key"] = f"{node}_{condition}"
                    st.number_input(condition, **st_kwargs)
        elif arg_types[node] == "slider":
            st_kwargs["min_value"] = ranges[node][0]
            st_kwargs["max_value"] = ranges[node][1]
            st.slider(node, **st_kwargs)
        elif arg_types[node] == "bool":
            # streamlit.radio does not accept a 'value' kwarg; use checkbox
            # for boolean inputs which supports 'value' and the same
            # on_change/key/args parameters.
            st.checkbox(
                node,
                value=values[node],
                key=st_kwargs.get("key"),
                on_change=st_kwargs.get("on_change"),
                args=st_kwargs.get("args"),
            )
        else:
            widget = ARG_TYPE_WIDGET_MAP[arg_types[node]]
            widget(node, **st_kwargs)
    else:
        st.number_input(node, **st_kwargs)


def display_factory(dag, nodes, funcs, values, arg_types, ranges, col):
    """
    Display the nodes of a dag with number of slider inputs
    """
    readers = _input_readers(dag, values, arg_types)
    with col:
        for node in nodes:
            st_kwargs = dict(
                value=_first_input(values[node], arg_types.get(node)),
                on_change=_update_nodes,
                args=(dag, node, funcs, readers),
                key=node,
            )
            display_node(node, arg_types, ranges, values, st_kwargs)
        st.button(
            "Reload DAG from root nodes",
            on_click=_reload_nodes,
            args=(dag, funcs, readers),
        )


def reload_nodes(dag, funcs):
    """
    Updates all nodes based on the values of the root nodes
    """
    _reload_nodes(dag, funcs, _default_readers(dag))


def _reload_nodes(dag, funcs, readers):
    _recompute([x for x in dag.var_nodes if x not in dag.roots], funcs, readers)


def update_nodes(dag, node_ch, funcs):
    """
    Updates successors of a changed node, each after the nodes it depends on
    """
    _update_nodes(dag, node_ch, funcs, _default_readers(dag))


def _update_nodes(dag, node_ch, funcs, readers):
    to_update = set(successors(dag.graph, node_ch))
    _recompute([x for x in dag.var_nodes if x in to_update], funcs, readers)


def _recompute(nodes, funcs, readers):
    for node in nodes:
        st.session_state[node] = _compute_node_value(node, funcs, readers)


def _input_readers(dag, values, arg_types, *, is_static=False):
    """
    For each root whose value isn't what its input holds, the function that reads it:
    a list is edited as text, and a dict has an input for each of its values.

    :param values: The first value of each node
    :param arg_types: The type of input of each root
    :param is_static: Whether it is for a static page
    """
    readers = {}
    for name in dag.sig.names:
        first = values.get(name)
        annotation = dag.sig.annotations.get(name)
        if isinstance(first, Mapping) and arg_types.get(name) == "dict":
            readers[name] = partial(_read_dict, name, first)
        elif isinstance(first, (list, tuple)):
            readers[name] = partial(_read_list, name, first, annotation)
        elif is_static and "typing.Iterable" in str(annotation):
            # static pages read the text of these as a list even if a text is the default
            readers[name] = partial(_read_list, name, [], annotation)
    return readers


def _default_readers(dag, *, is_static=False):
    (config,) = get_default_configs([dag])
    values = get_root_values(dag)
    if is_static:
        for name in dag.sig.names:
            annotation = str(dag.sig.annotations.get(name))
            if "typing.Mapping" in annotation and not values.get(name):
                # (what the static pages always read for these)
                values[name] = DFLT_VALS[Mapping[str, int]]
    readers = _input_readers(dag, values, config["arg_types"], is_static=is_static)
    return {name: partial(_held_or_read, name, read) for name, read in readers.items()}


def _held_or_read(name, read):
    """What a page of one's own holds as a dict under ``name``, else what ``read`` gives"""
    held = st.session_state.get(name)
    return held if isinstance(held, Mapping) else read()


def _value_of(name, readers):
    """The value of an input or a node; a KeyError if the page doesn't have it"""
    return readers[name]() if name in readers else st.session_state[name]


def _read_dict(name, first):
    keys = {k: f"{name}_{k}" for k in first}
    if not first:
        return st.session_state.get(name, {})
    if all(key in st.session_state for key in keys.values()):
        return {k: st.session_state[key] for k, key in keys.items()}
    return st.session_state[name]


def _read_list(name, first, annotation):
    held = st.session_state[name]
    if not isinstance(held, str):  # a range slider, a multiselect...
        return held
    if held in (_list_text(first), str(first)):  # as text, some lists change
        return copy(first)
    item_types = [t for t in get_type_args(annotation) if t is not ...]
    item_type = item_types[0] if len(item_types) == 1 else None
    if first and all(isinstance(item, str) for item in first):
        item_type = str
    is_text = item_type is str
    items = (item.strip() for item in _unbracketed(held).split(","))
    mk = getattr(first, "_make", type(first))  # (that of a namedtuple)
    return mk(item if is_text else _plain_value(item) for item in items if item)


def _unbracketed(text):
    """The text without the brackets around all of it"""
    match = re.fullmatch(r"\s*(?:\[([^\[\]()]*)\]|\(([^\[\]()]*)\))\s*", text)
    return text if match is None else match[1] or match[2] or ""


def _first_input(value, arg_type):
    """What an input of type ``arg_type`` shows for ``value``: a list is edited as text"""
    is_text = arg_type in ("list", "text") and isinstance(value, (list, tuple))
    return _list_text(value) if is_text else value


def _list_text(items):
    return ", ".join(map(str, items))


def _plain_value(text):
    """
    >>> [_plain_value(x) for x in ("1", "1.5", "True", "a")]
    [1, 1.5, True, 'a']
    """
    for read in (int, float):
        try:
            return read(text)
        except ValueError:
            pass
    return {"True": True, "False": False, "None": None}.get(text, text)


def _compute_node_value(node, funcs, readers):
    """
    Compute the value for `node` by calling its function using positional
    arguments for POSITIONAL_ONLY parameters and keyword arguments for the
    remaining parameters. Values are taken from the inputs of the page.
    """
    func_node = funcs[node]
    func = func_node.func
    sig = inspect.signature(func)
    args = []
    kwargs = {}
    for name, param in sig.parameters.items():
        try:
            value = _value_of(name, readers)
        except KeyError:
            # If the parameter isn't on the page but has a default,
            # omit it so the function can use its default value.
            if _has_default(param):
                continue
            raise

        if param.kind == Parameter.POSITIONAL_ONLY:
            args.append(value)
        elif param.kind == Parameter.VAR_POSITIONAL:  # expect an iterable
            args.extend(value)
        elif param.kind == Parameter.VAR_KEYWORD:  # expect a mapping
            kwargs.update(value)
        else:
            kwargs[name] = value

    return func(*args, **kwargs)


# ------------------------------------ STANDARD UTILS ------------------------------------


def get_root_values(dag):
    """
    Returns the default values for all the root nodes found in dag
    """
    root_defaults = dict()
    # i2's NotSet sentinel means "no default": fall back on the annotation or 0.0
    defaults = {k: v for k, v in dag.sig.defaults.items() if not is_not_set(v)}
    for name in dag.sig.names:
        if name in defaults:
            dflt = defaults[name]
            if dflt is not None:
                root_defaults[name] = dflt
        elif name in dag.sig.annotations:
            annotation = dag.sig.annotations[name]
            root_defaults[name] = _for_annotation(DFLT_VALS, annotation, 0.0)
        else:
            root_defaults[name] = 0.0
        if isinstance(root_defaults.get(name), (list, dict)):  # functions may change it
            root_defaults[name] = copy(root_defaults[name])
    return root_defaults


def get_func_values(defaults, funcs):
    """
    Returns the default values for all the FuncNodes in funcs using the root defaults in defaults
    """
    func_defaults = defaults
    for name in funcs:
        func_node = funcs[name]
        if set(func_node.sig.names).issubset(set(list(func_defaults.keys()))):
            kwargs = dict()
            for arg_name in func_node.sig.names:
                kwargs[arg_name] = func_defaults[arg_name]
            func_defaults[name] = func_node.func(**kwargs)
    return func_defaults


def get_values(dag, funcs):
    """
    Returns default values for all the nodes found in dag
    """
    root_defaults = get_root_values(dag)
    func_defaults = get_func_values(root_defaults, funcs)
    return func_defaults


def get_nodes(dag):
    """
    Returns the names of all nodes found in dag
    """
    nodes = dag.sig.names
    for node in dag.nodes:
        if node not in nodes and isinstance(node, str):
            nodes.append(node)
    return nodes


def get_funcs(dag):
    """
    Returns the names of all the FuncNodes found in dag
    """
    funcs = dict()
    for func_node in dag.func_nodes:
        funcs[func_node.name[:-1]] = func_node
    return funcs


def get_from_configs(configs):
    """
    Obtains information from user defined configs
    """
    arg_types = configs["arg_types"]
    ranges = None if "ranges" not in configs else configs["ranges"]
    return arg_types, ranges


def get_default_configs(dags):
    """
    Returns default configs based on dags if the user did not provide them
    """
    configs = []
    for dag in dags:
        config = {"arg_types": {}}
        for node in dag.roots:
            if node in dag.sig.annotations:
                config["arg_types"][node] = _for_annotation(
                    DFLT_ANNOT_ARGTYPE_MAP, dag.sig.annotations[node], "num"
                )
            else:
                config["arg_types"][node] = "num"
        configs.append(config)
    return configs


def check_configs(dags, configs):
    """
    Checks the user defined configs to prevent errors
    """
    if len(configs) != len(dags):
        st_error("You need to define configs for all of your DAGs!")
    for dag, config in zip(dags, configs):
        # config should be a dict containing an 'arg_types' mapping
        if not isinstance(config, dict):
            st_error(
                'Each config must be a dict containing "arg_types" and optional "ranges".'
            )

        if "arg_types" not in config:
            st_error("You need to define an argument type for your root nodes!")
        else:
            # ensure arg_types provides an entry per root node
            if len(config["arg_types"]) < len(dag.roots):
                st_error(
                    "You need to define an argument type for all of your root nodes!"
                )

            # if any of the arg types is a slider, ensure ranges are provided
            if "slider" in config["arg_types"].values():
                if "ranges" not in config:
                    st_error(
                        "You need to define slider ranges if you want to set slider as an argument type!"
                    )


def st_error(message):
    """
    Raises a streamlit error with the given message
    """
    st.error(message)
    st.stop()
