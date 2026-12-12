"""A basic binary Min-Heap, used to keep the Top-K highest-scoring results."""


class MinHeap:
    """Smallest score at the root. Entries are (score, -insertion_order, item), so ties never compare items."""

    def __init__(self):
        self._data = []
        self._counter = 0

    def __len__(self):
        return len(self._data)

    def peek(self):
        """Return (score, item) of the smallest entry without removing it."""
        score, _, item = self._data[0]
        return score, item

    def push(self, score, item):
        self._counter += 1
        self._data.append((score, -self._counter, item))
        self._sift_up(len(self._data) - 1)

    def pop(self):
        """Remove and return (score, item) of the smallest entry. O(log n)."""
        data = self._data
        data[0], data[-1] = data[-1], data[0]
        score, _, item = data.pop()
        if data:
            self._sift_down(0)
        return score, item

    @staticmethod
    def _less(a, b):
        return (a[0], a[1]) < (b[0], b[1])

    def _sift_up(self, i):
        data = self._data
        while i > 0:
            parent = (i - 1) // 2
            if not self._less(data[i], data[parent]):
                break
            data[i], data[parent] = data[parent], data[i]
            i = parent

    def _sift_down(self, i):
        data, n = self._data, len(self._data)
        while True:
            smallest, left, right = i, 2 * i + 1, 2 * i + 2
            if left < n and self._less(data[left], data[smallest]):
                smallest = left
            if right < n and self._less(data[right], data[smallest]):
                smallest = right
            if smallest == i:
                return
            data[i], data[smallest] = data[smallest], data[i]
            i = smallest


def top_k(scored_items, k):
    """Return the k highest (score, item) pairs, best first, using a heap of size k: O(n log k).

    Fewer than k items simply returns all of them. On equal scores the earlier item ranks first.
    """
    if k <= 0:
        return []
    heap = MinHeap()
    for score, item in scored_items:
        if len(heap) < k:
            heap.push(score, item)
        elif score > heap.peek()[0]:   # better than the weakest of the current Top-K
            heap.pop()
            heap.push(score, item)
    results = []
    while len(heap):
        results.append(heap.pop())
    results.reverse()                  # popped weakest-first, so reverse for descending order
    return results
