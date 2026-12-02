"""Detector controls and checks, and verifier oracles, for a real Django Oscar shop.

The shop itself is third-party code (benchmark/oscar_site, installed by scripts/setup_oscar.py).
Only the cart journey is covered. Like the benchmark shop's, these are scripted, site-specific
controls written from the page structure: they show the pipeline on real code, not that the
tool can test an arbitrary site.
"""
