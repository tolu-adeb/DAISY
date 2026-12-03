"""Written hypothesis families. Each is a small parameterised rule with its reasoning written down."""
from .orb import ORB
from .rulebook import rulebook_signals

FAMILIES = {"orb": ORB}
