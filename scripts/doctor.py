#!/usr/bin/env python
"""Run Sai doctor."""

from sai.interfaces.cli.main import cli

if __name__ == "__main__":
    cli(args=["doctor"], standalone_mode=True)
