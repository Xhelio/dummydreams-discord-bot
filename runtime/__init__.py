"""Runtime seams shared by the Discord loop and the Flask web layer.

This package is deliberately small: it owns the *contract* between the two
runtimes that live in the same process. Web code must depend on these modules
instead of importing ``main`` or reaching into ``sys.modules``.
"""
