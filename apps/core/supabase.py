"""Keep Trackwise's tables off Supabase's public Data API.

Supabase can publish tables in the "public" schema over the web to its anon and authenticated roles.
Trackwise never uses that API, so after every migrate its tables get row level security with no policies
and those roles lose their grants. The app is the tables' owner, so its own access is unaffected.
"""
from django.db import connections

API_ROLES = ("anon", "authenticated")


def protect_tables(using="default"):
    """Returns the tables changed. Does nothing on databases without Supabase's roles."""
    connection = connections[using]
    if connection.vendor != "postgresql":
        return []
    tables = connection.introspection.django_table_names(only_existing=True) + ["django_migrations"]
    changed = []
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", [list(API_ROLES)])
        roles = [row[0] for row in cursor.fetchall()]
        if not roles:
            return []
        cursor.execute(
            "SELECT c.relname FROM pg_class c "
            "WHERE c.relkind = 'r' AND c.relname = ANY(%s) AND c.relnamespace = current_schema()::regnamespace "
            "AND (NOT c.relrowsecurity OR EXISTS (SELECT 1 FROM unnest(%s::text[]) r "
            "     WHERE has_table_privilege(r, c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE'))) "
            "ORDER BY c.relname",
            [tables, roles],
        )
        changed = [row[0] for row in cursor.fetchall()]
        for table in changed:
            name = connection.ops.quote_name(table)
            cursor.execute(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")
            cursor.execute(f"REVOKE ALL ON TABLE {name} FROM {', '.join(roles)}")
    return changed


def protect_after_migrate(sender, using="default", **kwargs):
    protect_tables(using)
