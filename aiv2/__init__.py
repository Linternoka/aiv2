# -*- coding: utf-8 -*-
"""aiv2 — a small AI-friendly CLI for A.I.VOICE2 Editor."""
__version__ = "0.5.2"


class Aiv2Error(Exception):
    """Error that carries a stable machine-readable code."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)
