"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()

# Money market fund rates (e.g. CIC's) are read every day by the app itself; see apps/accounting/fund_rates.py.
from apps.accounting.fund_rates import start_daily_checks  # noqa: E402

start_daily_checks()
