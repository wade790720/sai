#!/usr/bin/env python
"""Launch Sai once (end-to-end tick)."""

from sai.interfaces.cli.main import cli

if __name__ == "__main__":
    cli(args=["run", "--once"], standalone_mode=True)
