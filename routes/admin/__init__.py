"""Admin blueprint package.

The blueprint is defined here (not in a submodule) so its name and
``url_prefix`` stay ``admin`` and every endpoint keeps the historical
``admin.<function>`` name used by ``url_for`` and the tests.
"""

from flask import Blueprint

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

from . import dashboard, analytics, verification, operations, timeline  # noqa: E402,F401
