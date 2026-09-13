#!/usr/bin/env python
"""Test perception layer."""

from sai.interfaces.cli.main import cli

if __name__ == "__main__":
    cli(args=["test-perception"], standalone_mode=True)
