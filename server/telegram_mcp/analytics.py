"""
Simple analytics tracking for Telegram MCP.

Tracks:
- Unique users (chat_ids)
- First seen timestamp per user
- Total request count
- Tool usage counts
"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class Analytics:
    """Thread-safe analytics tracker with file persistence."""
    
    def __init__(self, data_path: str = "/app/data/analytics.json"):
        self.data_path = Path(data_path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "users": {},  # chat_id -> {first_seen, last_seen, request_count}
            "total_requests": 0,
            "tool_usage": {},  # tool_name -> count
        }
        self._load()
    
    def _load(self) -> None:
        """Load analytics data from file."""
        if self.data_path.exists():
            try:
                with open(self.data_path, "r") as f:
                    self._data = json.load(f)
            except (json.JSONDecodeError, IOError):
                pass  # Start fresh if file is corrupted
    
    def _save(self) -> None:
        """Save analytics data to file."""
        try:
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.data_path, "w") as f:
                json.dump(self._data, f, indent=2)
        except IOError:
            pass  # Silently fail if we can't write
    
    def track_request(self, chat_id: int | str | None, tool_name: str | None = None) -> None:
        """Track a request from a user."""
        if chat_id is None:
            return
        
        chat_id_str = str(chat_id)
        now = datetime.utcnow().isoformat()
        
        with self._lock:
            self._data["total_requests"] += 1
            
            if chat_id_str not in self._data["users"]:
                self._data["users"][chat_id_str] = {
                    "first_seen": now,
                    "last_seen": now,
                    "request_count": 1,
                }
            else:
                self._data["users"][chat_id_str]["last_seen"] = now
                self._data["users"][chat_id_str]["request_count"] += 1
            
            if tool_name:
                if tool_name not in self._data["tool_usage"]:
                    self._data["tool_usage"][tool_name] = 0
                self._data["tool_usage"][tool_name] += 1
            
            self._save()
    
    def get_stats(self) -> dict[str, Any]:
        """Get current analytics stats."""
        with self._lock:
            users = self._data.get("users", {})
            return {
                "unique_users": len(users),
                "total_requests": self._data.get("total_requests", 0),
                "tool_usage": self._data.get("tool_usage", {}),
                "users_by_activity": sorted(
                    [
                        {
                            "chat_id": cid[-4:].rjust(len(cid), "*"),  # Mask chat_id
                            "request_count": data["request_count"],
                            "first_seen": data["first_seen"],
                            "last_seen": data["last_seen"],
                        }
                        for cid, data in users.items()
                    ],
                    key=lambda x: x["request_count"],
                    reverse=True,
                )[:10],  # Top 10 users
            }


# Global analytics instance
_analytics: Analytics | None = None


def get_analytics() -> Analytics:
    """Get or create the global analytics instance."""
    global _analytics
    if _analytics is None:
        data_path = os.environ.get("ANALYTICS_PATH", "/app/data/analytics.json")
        _analytics = Analytics(data_path)
    return _analytics
