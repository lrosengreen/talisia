#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    # The development server gets debug mode; nothing else does. See config/settings.py.
    if 'runserver' in sys.argv:
        os.environ.setdefault('TALISIA_DEBUG', '1')
    # The automated tests must give the same result on every computer, whatever its
    # talisia.env says about plant numbers. Tests that need a prefix set one themselves.
    if 'test' in sys.argv:
        os.environ.update(TALISIA_NUMBER_PREFIX='', TALISIA_NUMBERS_MAY_CHANGE='')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
