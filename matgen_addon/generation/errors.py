"""Errors raised by the generation package.

Messages are written for the end user: the operator shows them as-is in
Blender's status bar and in the MatGen panel.
"""


class ProviderError(Exception):
    """A provider could not produce images (bad key, no credits, network...)."""
