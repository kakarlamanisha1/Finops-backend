from app.database.db_manager import DatabaseManager
db = DatabaseManager()
rows = db.execute_query_fetch('SELECT bu_id, category, insight FROM recommendations')
print(f"Total Recommendations: {len(rows)}")
for r in rows:
    print(f"BU: {r[0]} | Category: {r[1]} | Insight: {r[2]}")
