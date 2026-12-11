"""Drivers for the outer-loop acceptance scenarios.

Scenarios reach knotica only through these modules. A driver either binds a
surface that already exists (the MCP server, the command line, a vault's git
history) or stays unbound, raising ``UnboundDriverError`` with the words of the
assumption it stands for, until a driver-binding step connects it to the
designed interface.
"""


class UnboundDriverError(NotImplementedError):
    """Raised by a driver whose surface has not been designed and bound yet."""
