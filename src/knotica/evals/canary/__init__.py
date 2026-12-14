"""The canary holdout: a second frozen set per topic, written and read only by its own acts.

The import surface is :mod:`~knotica.evals.canary.seal`'s names and nothing more, so
importing the package never loads the loader or any module that reaches a model:
a report may import the seal and never parse a canary question.
"""

from knotica.evals.canary import seal
from knotica.evals.canary.seal import *  # noqa: F403

__all__ = list(seal.__all__)
