from django.core.management import call_command
from django.db import migrations


TABLE_NAME = "admrail_cache"


def create_cache_table(apps, schema_editor):
    connection = schema_editor.connection
    if TABLE_NAME not in connection.introspection.table_names():
        call_command(
            "createcachetable",
            TABLE_NAME,
            database=connection.alias,
            verbosity=0,
        )


def drop_cache_table(apps, schema_editor):
    connection = schema_editor.connection
    if TABLE_NAME in connection.introspection.table_names():
        with connection.cursor() as cursor:
            cursor.execute(f"DROP TABLE {connection.ops.quote_name(TABLE_NAME)}")


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0003_mfafailure"),
    ]

    operations = [
        migrations.RunPython(create_cache_table, drop_cache_table),
    ]
