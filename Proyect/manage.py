#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import sys, os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv # Importa la biblioteca

def main():
    """Run administrative tasks."""
    load_dotenv() # Carga las variables del archivo .env

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'central_proyect.settings.dev')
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
