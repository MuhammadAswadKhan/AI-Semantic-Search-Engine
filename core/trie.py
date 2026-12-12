"""Trie (prefix tree) for autocomplete. Independent of the UI."""
from core.min_heap import top_k


class TrieNode:
    __slots__ = ("children", "weight")

    def __init__(self):
        self.children = {}
        self.weight = 0   # > 0 means a word ends here; value = how common the word is


class Trie:
    def __init__(self):
        self.root = TrieNode()
        self.size = 0

    def insert(self, word, weight=1):
        word = word.lower().strip()
        if not word:
            return
        node = self.root
        for char in word:
            node = node.children.setdefault(char, TrieNode())
        if node.weight == 0:
            self.size += 1
        node.weight = max(weight, 1)

    def _find(self, prefix):
        node = self.root
        for char in prefix:
            node = node.children.get(char)
            if node is None:
                return None
        return node

    def __contains__(self, word):
        node = self._find(word.lower())
        return node is not None and node.weight > 0

    def autocomplete(self, prefix, limit=8):
        """Words starting with prefix, most common first (alphabetical on ties). [] if none match."""
        prefix = prefix.lower().strip()
        if not prefix:
            return []
        start = self._find(prefix)
        if start is None:
            return []
        found, stack = [], [(prefix, start)]
        while stack:                                   # iterative DFS, alphabetical order
            word, node = stack.pop()
            if node.weight:
                found.append((node.weight, word))
            for char in sorted(node.children, reverse=True):
                stack.append((word + char, node.children[char]))
        return [word for _, word in top_k(found, limit)]
