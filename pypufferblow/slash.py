"""
Slash commands: how a handler's parameters become the command's options.

A parameter's type says what the person is asked for; one with a default may be left out::

    @bot.slash("roll", description="Roll dice")
    def roll(ctx, sides: int = 6): ...
"""

from __future__ import annotations

__all__ = ["ChannelId", "UserId", "slash_options"]

import inspect
from types import NoneType, UnionType
from typing import Any, NewType, Union, get_args, get_origin, get_type_hints

#: A parameter annotated with these is picked from the server's people or channels, and arrives as the id.
UserId = NewType("UserId", str)
ChannelId = NewType("ChannelId", str)

_OPTION_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    UserId: "user",
    ChannelId: "channel",
}


def slash_options(handler: Any) -> list[dict[str, Any]]:
    """The options of a slash command, from the handler's parameters after ``ctx``.

    Raises:
        TypeError: A parameter cannot be an option.
    """
    hints = get_type_hints(handler)
    options = []
    for parameter in list(inspect.signature(handler).parameters.values())[1:]:
        annotation = hints.get(parameter.name, str)
        if get_origin(annotation) in (Union, UnionType):  # "int | None" asks for an int
            annotation = next(kind for kind in get_args(annotation) if kind is not NoneType)
        named = parameter.kind in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY)
        if not named or annotation not in _OPTION_TYPES:
            raise TypeError(
                f"{handler.__name__}: parameter {parameter.name!r} cannot be a slash command option; "
                "use str, int, float, bool, UserId or ChannelId"
            )
        options.append(
            {
                "name": parameter.name,
                "type": _OPTION_TYPES[annotation],
                "required": parameter.default is parameter.empty,
            }
        )
    return options
