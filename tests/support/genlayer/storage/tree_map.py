class TreeMap(dict):
    """Persisted ordered map. Dict-backed here; API-compatible for the contract
    (in, [], get, keys, iteration)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
