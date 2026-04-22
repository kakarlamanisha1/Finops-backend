import sqlite3

conn = sqlite3.connect('data/finops.db')

deleted_raw = conn.execute(
    'DELETE FROM zamil_general_raw WHERE BU_ID = "0" OR Date = "0"'
).rowcount

deleted_ins = conn.execute(
    'DELETE FROM zamil_general_insights WHERE BU_ID = "0" OR Date = "0"'
).rowcount

conn.commit()
conn.close()

print(f'Cleaned {deleted_raw} stale row(s) from zamil_general_raw.')
print(f'Cleaned {deleted_ins} stale row(s) from zamil_general_insights.')
print('Done.')
