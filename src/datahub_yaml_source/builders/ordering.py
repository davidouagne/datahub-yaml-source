from collections import defaultdict, deque
from collections.abc import Callable, Hashable, Iterable
from typing import TypeVar

Doc = TypeVar("Doc")
Key = TypeVar("Key", bound=Hashable)


def parents_first(
    docs: Iterable[Doc],
    key_of: Callable[[Doc], Key],
    parent_key_of: Callable[[Doc], Key | None],
) -> list[Doc]:
    """Order documents so that every parent precedes its children (Kahn's algorithm).

    Documents with the same key declare the same entity: all are kept, together and in
    their original order. A parent that no document declares is ignored. The entities of
    a cycle, and those below it, come last in their original order.
    """
    docs_by_key: dict[Key, list[Doc]] = {}
    for doc in docs:
        docs_by_key.setdefault(key_of(doc), []).append(doc)

    children: dict[Key, list[Key]] = defaultdict(list)
    parents_left: dict[Key, int] = {}
    for key, same_entity in docs_by_key.items():
        parents = {
            parent
            for doc in same_entity
            if (parent := parent_key_of(doc)) is not None and parent in docs_by_key
        }
        parents_left[key] = len(parents)
        for parent in parents:
            children[parent].append(key)

    queue = deque(key for key, count in parents_left.items() if count == 0)
    order: list[Key] = []
    while queue:
        key = queue.popleft()
        order.append(key)
        for child in children[key]:
            parents_left[child] -= 1
            if parents_left[child] == 0:
                queue.append(child)

    placed = set(order)
    order.extend(key for key in docs_by_key if key not in placed)
    return [doc for key in order for doc in docs_by_key[key]]
