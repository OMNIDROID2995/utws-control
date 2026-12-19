#!/usr/bin/env python3
"""Startet die App direkt aus dem Quellbaum, ohne Installation:  python3 desktop/run.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from utws5.ui.app import main  # noqa: E402

sys.exit(main())
