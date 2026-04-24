import sys
import os
import time
from pprint import pprint

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.rag_engine import RagEngine

if __name__ == "__main__":
    print("-" * 50)
    print("FINOPS RAG PERFORMANCE & CACHING DIAGNOSTIC")
    print("-" * 50)
    
    rag = RagEngine()
    test_question = "What is the net revenue for Zamil Offshore?"
    test_session = "perf_test_session_v1"
    
    print("\n[ITERATION 1] Ask question (cache miss expected)...")
    result1 = rag.ask(test_question, test_session)
    
    print(f"-> Cache Hit: {result1['metrics']['cache_hit']}")
    print(f"-> SQL Gen Time: {result1['metrics']['sql_generation_ms']} ms")
    
    # Prove that it saved to postgres chat history
    history1 = rag.db.get_recent_chat(test_session)
    print(f"-> History saved in DB: {len(history1)} records")
    
    time.sleep(1)
    
    print("\n[ITERATION 2] Ask exact same question (cache hit expected)...")
    result2 = rag.ask(test_question, test_session)
    
    print(f"-> Cache Hit: {result2['metrics']['cache_hit']}")
    print(f"-> SQL Gen Time: {result2['metrics']['sql_generation_ms']} ms")
    print(f"-> Answer returned OK: {not result2['error']}")
    
    history2 = rag.db.get_recent_chat(test_session)
    print(f"-> History saved in DB: {len(history2)} records")
    print("-" * 50)
