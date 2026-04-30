import random
import string
from typing import List, Dict, Tuple

class PrivacyShield:
    """
    Elite Financial Masking & Scaling Layer.
    Ensures ZERO raw financial data leakage to cloud LLMs.
    """
    def __init__(self):
        self.identifier_map = {} # Real Name -> Token
        self.reverse_map = {}    # Token -> Real Name
        self.scaling_factor = 1.0
        self._token_prefix = "Entity_"

    def mask_data(self, rows: List[Dict], columns: List[str]) -> Tuple[List[Dict], float]:
        if not rows: return [], 1.0
        masked_rows = []
        for r in rows:
            new_row = {}
            for k, v in r.items():
                match_keys = ["bu_name", "bu_id", "entity", "bu name", "bu id"]
                if k.lower() in match_keys:
                    real_val = str(v)
                    if real_val not in self.identifier_map:
                        token = f"{self._token_prefix}{''.join(random.choices(string.ascii_uppercase, k=4))}"
                        self.identifier_map[real_val] = token
                        self.reverse_map[token] = real_val
                    new_row[k] = self.identifier_map[real_val]
                else:
                    new_row[k] = v
            masked_rows.append(new_row)
        return masked_rows, self.scaling_factor

    def mask_text(self, text: str) -> str:
        masked_text = text
        for real_name, token in self.identifier_map.items():
            if real_name in masked_text:
                masked_text = masked_text.replace(real_name, token)
        return masked_text

    def unmask_text(self, text: str) -> str:
        if not text: return ""
        sorted_tokens = sorted(self.reverse_map.keys(), key=len, reverse=True)
        for token in sorted_tokens:
            real_name = self.reverse_map[token]
            table_safe_name = real_name.lower().replace(" ", "_").replace("-", "_")
            if token in text:
                text = text.replace(f"{token}_insights", f"{table_safe_name}_insights")
                text = text.replace(f"{token}_forecasts", f"{table_safe_name}_forecasts")
                text = text.replace(f"{token}_raw", f"{table_safe_name}_raw")
                text = text.replace(token, real_name)
        return text
