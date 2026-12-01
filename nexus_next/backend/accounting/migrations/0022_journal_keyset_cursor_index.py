from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("accounting", "0021_journal_responsibility_actors"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="journalentry",
            index=models.Index(
                fields=("company", "branch", "-entry_date", "-id"),
                include=("status",),
                name="je_company_branch_cursor_idx",
            ),
        ),
    ]
