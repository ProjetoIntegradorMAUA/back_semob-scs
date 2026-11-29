from datetime import datetime, timedelta

from pymongo import ReturnDocument
from pymongo.database import Database


class PasswordResetRepository:
    def __init__(self, database: Database):
        self.collection = database.password_resets

    def issue(self, email: str, code_hash: str, now: datetime) -> bool:
        previous = self.collection.find_one({"email": email})
        if previous and previous["created_at"] > now - timedelta(seconds=60):
            return False
        self.collection.replace_one(
            {"email": email},
            {
                "email": email,
                "code_hash": code_hash,
                "created_at": now,
                "expires_at": now + timedelta(minutes=10),
                "attempts": 0,
                "consumed": False,
            },
            upsert=True,
        )
        return True

    def consume(self, email: str, code_hash: str, now: datetime) -> bool:
        active = {
            "email": email,
            "expires_at": {"$gt": now},
            "attempts": {"$lt": 5},
            "consumed": False,
        }
        consumed = self.collection.find_one_and_update(
            {**active, "code_hash": code_hash},
            {"$set": {"consumed": True}},
            return_document=ReturnDocument.AFTER,
        )
        if consumed:
            return True
        self.collection.update_one(active, {"$inc": {"attempts": 1}})
        return False

    def discard(self, email: str) -> None:
        self.collection.delete_one({"email": email})
