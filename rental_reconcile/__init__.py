"""Rental Reconcile: Location Relue (pool idea 490).

Reads one rental operator's rentals, post-return charges, rate
card and per-car document expiries from CSV files, and reconciles
every rental against its own agreement: excess kilometres and fuel
or charge-level differences computed on the operator's own rates,
damage files opened when the return record differs from the out
record, toll, ticket and parking charges matched to the exact
rental that incurred them, fleet use totalled per car and per
location, and document currency counted down per car. Produces a
dated register in Markdown and JSON. Local only: files in, files
out, nothing is sent anywhere and no rental system is called.
"""

__version__ = "0.1.0"
