from app.database.db_manager import DatabaseManager
db = DatabaseManager()
db.execute_query('DELETE FROM recommendations')
print("Recommendations table cleared.")
