import sys, os
sys.path.append(os.getcwd())
from app.core.rag_engine import RagEngine

rag = RagEngine()

# Clear redis for a fresh test
try:
    rag.redis_client.flushall()
    print("Redis Flushed")
except:
    print("Redis not available or failed to flush")

session = 'final_verify_session'
q = 'What is the total revenue?'

print('\n--- Test 1 (New Question) ---')
res1 = rag.ask(q, session)
print(f"Status: {'Success' if not res1.get('error') else 'Failed'}")
if res1.get('error'): print(f"Error: {res1.get('answer')}")
print(f"Cache Hit: {res1['metrics']['cache_hit']}")
print(f"Latency: {res1['metrics']['total_latency_ms']}ms")

print('\n--- Test 2 (Same Question - Cache) ---')
res2 = rag.ask(q, session)
print(f"Status: {'Success' if not res2.get('error') else 'Failed'}")
print(f"Cache Hit: {res2['metrics']['cache_hit']}")
print(f"Latency: {res2['metrics']['total_latency_ms']}ms")

print('\n--- Test 3 (DB History Check) ---')
history = rag.db.get_recent_chat(session)
print(f"History Records in DB: {len(history)}")
for h in history:
    print(f"  - Q: {h['q']}")
