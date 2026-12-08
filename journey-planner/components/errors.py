"""The one failure every component reports in the same way."""


class SourceUnavailable(Exception):
    """A data source could not answer: unreachable, too slow, or a broken answer.

    Never raise this for "nothing found": an empty result is a successful
    answer. Each component has its own subclass, so a caller can tell which
    source failed; `planner.providers.ProviderError` is this class.
    """
