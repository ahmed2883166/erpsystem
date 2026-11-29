from django.db import migrations, models


class Migration(migrations.Migration):
    # This index serves both the company/branch journal list ordering and
    # index-only aggregation for the journal summary endpoint. Build it
    # concurrently because production journal tables can contain millions
    # of rows and must remain writable during deployment.
    atomic = False

    dependencies = [
        ("accounting", "0015_account_period_balance_line_count"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                        "je_company_branch_order_idx "
                        "ON accounting_journalentry "
                        "(company_id, branch_id, entry_date DESC, entry_number DESC) "
                        "INCLUDE (status)"
                    ),
                    reverse_sql=(
                        "DROP INDEX CONCURRENTLY IF EXISTS "
                        "je_company_branch_order_idx"
                    ),
                ),
            ],
            state_operations=[
                migrations.AddIndex(
                    model_name="journalentry",
                    index=models.Index(
                        fields=["company", "branch", "-entry_date", "-entry_number"],
                        include=["status"],
                        name="je_company_branch_order_idx",
                    ),
                ),
            ],
        ),
    ]
