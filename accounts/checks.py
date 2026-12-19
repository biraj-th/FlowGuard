"""
System check (Week 10): the PostgreSQL database must use UTF-8.

A database created as SQL_ASCII (the default of some server installs) stores
English text fine and fails on the first name or comment in Devanagari or
with an accent, with a 500 (week08_bugs ENV-01). Django runs database checks
before `migrate` and on `manage.py check --database default`, so a wrong
database is refused before it holds any data. It lives in the first local
app because config/ is not an app; it concerns the whole project.
"""

from django.core.checks import Error, Tags, register
from django.db import connections


@register(Tags.database)
def database_is_utf8(app_configs, databases=None, **kwargs):
    errors = []
    for alias in databases or ():
        connection = connections[alias]
        if connection.vendor != "postgresql":
            continue
        with connection.cursor() as cursor:
            cursor.execute("SHOW server_encoding")
            encoding = cursor.fetchone()[0]
        if encoding != "UTF8":
            name = connection.settings_dict["NAME"]
            errors.append(Error(
                f"Database {alias!r} ({name}) uses {encoding}; FlowGuard needs UTF8.",
                hint="Create it with: CREATE DATABASE <name> ENCODING 'UTF8' TEMPLATE template0;",
                id="flowguard.E001",
            ))
    return errors
