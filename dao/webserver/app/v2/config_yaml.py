"""Update the YAML editor document while retaining its comments."""

from io import StringIO
from pathlib import Path
from typing import Any

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError as RoundTripError
from ruamel.yaml.scalarstring import ScalarString
from yaml.tokens import BlockEndToken, DocumentEndToken, StreamEndToken

from dao.prog.config.loader import read_v3_configuration


def _same_value(before: Any, after: Any) -> bool:
    # Python equality alone would treat True, 1, and 1.0 as interchangeable.
    if type(before) is not type(after):
        return False
    if isinstance(before, dict):
        before_keys = {(type(key), key) for key in before}
        after_keys = {(type(key), key) for key in after}
        return before_keys == after_keys and all(
            _same_value(value, after[key]) for key, value in before.items()
        )
    if isinstance(before, list):
        return len(before) == len(after) and all(
            _same_value(old, new) for old, new in zip(before, after, strict=False)
        )
    return before == after


def _update_sequence(document: CommentedSeq, before: list, after: list) -> None:
    # Match surviving items first so a move or deletion carries their comments.
    available = set(range(len(before)))
    matches = []
    for value in after:
        match = next(
            (index for index, old in enumerate(before) if index in available and _same_value(old, value)),
            None,
        )
        matches.append(match)
        if match is not None:
            available.remove(match)

    items = []
    comments = {}
    for index, (match, value) in enumerate(zip(matches, after, strict=False)):
        if match is None and len(before) == len(after) and index in available:
            match = index  # An edit in place can keep the item's comments.
        if match is None:
            items.append(value)
        else:
            items.append(_apply_changes(document[match], before[match], value))
            if match in document.ca.items:
                comments[index] = document.ca.items[match]

    del document[:]
    document.extend(items)
    document.ca.items.clear()
    document.ca.items.update(comments)


def _apply_changes(document: Any, before: Any, after: Any) -> Any:
    if _same_value(before, after):
        return document
    if isinstance(document, CommentedMap) and isinstance(before, dict) and isinstance(after, dict):
        for key in before.keys() - after.keys():
            del document[key]
            document.ca.items.pop(key, None)
        for key, value in after.items():
            if key not in before:
                document[key] = value
            elif not _same_value(before[key], value):
                document[key] = _apply_changes(document[key], before[key], value)
        return document
    if isinstance(document, CommentedSeq) and isinstance(before, list) and isinstance(after, list):
        _update_sequence(document, before, after)
        return document
    if isinstance(document, ScalarString) and isinstance(after, str):
        return type(document)(after)
    return after


def _split_footer(content: str) -> tuple[str, str, bool]:
    # A trailing comment belongs to the document, even when the YAML library
    # would attach it to the last entry. Token marks skip hashes inside scalars.
    tokens = yaml.scan(content)
    last_token = next(tokens)
    for token in tokens:
        if not isinstance(token, (BlockEndToken, StreamEndToken)):
            last_token = token
    end = last_token.end_mark
    if end.column:
        newline = content.find("\n", end.index)
        split = len(content) if newline == -1 else newline + 1
    else:
        split = end.index
    return content[:split], content[split:], isinstance(last_token, DocumentEndToken)


def render_config_yaml(path: Path, content: str, original: dict, updated: dict) -> str:
    """Render a form save and verify the resulting values with the DAO loader."""
    body, footer, explicit_end = _split_footer(content)
    round_trip = YAML(typ="rt")
    round_trip.preserve_quotes = True
    round_trip.indent(mapping=2, sequence=4, offset=2)
    round_trip.explicit_end = explicit_end
    try:
        document = round_trip.load(body)
        document = _apply_changes(document, original, updated)
        output = StringIO()
        round_trip.dump(document, output)
    except (RoundTripError, KeyError) as exc:
        raise ValueError("Could not preserve the YAML document. Use the raw configuration editor.") from exc
    rendered = output.getvalue() + footer
    if not _same_value(read_v3_configuration(StringIO(rendered), path), updated):
        raise ValueError("The YAML rewrite would change configuration values. Use the raw configuration editor.")
    return rendered
