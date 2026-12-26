"""Storage for detections and server settings.

Uses MongoDB when MONGODB_URI is set, and a local SQLite file otherwise.
"""

import asyncio
import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

logger = logging.getLogger("gatekeeper.database")

databaseErrors = (PyMongoError, sqlite3.Error)
defaultSqlitePath = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "gatekeeper.db"
)


class MongoStore:
    def __init__(self, uri, databaseName):
        self.client = AsyncMongoClient(uri)
        self.flagged = self.client[databaseName]["flaggedmessages"]
        self.guildConfig = self.client[databaseName]["guildconfig"]

    async def setup(self):
        try:
            await self.flagged.create_index([("authorID", 1), ("guildID", 1)])
            await self.guildConfig.create_index("guildID")
        except PyMongoError:
            # Indexes only make lookups faster, so carry on without them.
            logger.exception("Failed to create MongoDB indexes")

    async def close(self):
        await self.client.close()

    async def insertFlagged(self, document):
        await self.flagged.insert_one(document)

    async def countAll(self):
        return await self.flagged.estimated_document_count()

    async def countByAuthor(self, authorID, guildID=None):
        query = {"authorID": authorID}
        if guildID is not None:
            query["guildID"] = guildID
        return await self.flagged.count_documents(query)

    async def updateConfig(self, guildID, values):
        await self.guildConfig.update_one(
            {"guildID": guildID}, {"$set": values}, upsert=True
        )

    async def getConfig(self, guildID):
        return await self.guildConfig.find_one({"guildID": guildID}) or {}


class SqliteStore:
    flaggedColumns = (
        "uuid",
        "messageID",
        "authorID",
        "authorName",
        "guildID",
        "guildName",
        "channelID",
        "channelName",
        "content",
        "extractedText",
        "normalizedText",
        "collapsedText",
        "termsFound",
        "attachmentURL",
        "attachmentFilename",
        "deleted",
        "timestamp",
    )
    configColumns = ("detectionChannelID", "action", "actionThreshold")

    def __init__(self, path):
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        self.lock = threading.Lock()
        # Queries run in worker threads; the lock keeps them one at a time.
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row

    async def setup(self):
        await self._run(
            f"CREATE TABLE IF NOT EXISTS flaggedmessages ({', '.join(self.flaggedColumns)})"
        )
        await self._run(
            "CREATE INDEX IF NOT EXISTS flaggedByAuthor "
            "ON flaggedmessages (authorID, guildID)"
        )
        await self._run(
            "CREATE TABLE IF NOT EXISTS guildconfig "
            f"(guildID TEXT PRIMARY KEY, {', '.join(self.configColumns)})"
        )

    async def close(self):
        with self.lock:
            self.connection.close()

    async def _run(self, sql, parameters=()):
        def execute():
            with self.lock, self.connection:
                return self.connection.execute(sql, parameters).fetchall()

        return await asyncio.to_thread(execute)

    async def insertFlagged(self, document):
        row = {
            **document,
            "termsFound": json.dumps(document["termsFound"]),
            "timestamp": document["timestamp"].isoformat(),
        }
        placeholders = ", ".join("?" for _ in self.flaggedColumns)
        await self._run(
            f"INSERT INTO flaggedmessages ({', '.join(self.flaggedColumns)}) "
            f"VALUES ({placeholders})",
            [row[column] for column in self.flaggedColumns],
        )

    async def countAll(self):
        return (await self._run("SELECT COUNT(*) FROM flaggedmessages"))[0][0]

    async def countByAuthor(self, authorID, guildID=None):
        sql = "SELECT COUNT(*) FROM flaggedmessages WHERE authorID = ?"
        parameters = [authorID]
        if guildID is not None:
            sql += " AND guildID = ?"
            parameters.append(guildID)
        return (await self._run(sql, parameters))[0][0]

    async def updateConfig(self, guildID, values):
        # Column names come from this module, never from user input.
        columns = list(values)
        updates = ", ".join(f"{column} = excluded.{column}" for column in columns)
        await self._run(
            f"INSERT INTO guildconfig (guildID, {', '.join(columns)}) "
            f"VALUES (?, {', '.join('?' for _ in columns)}) "
            f"ON CONFLICT (guildID) DO UPDATE SET {updates}",
            [guildID, *values.values()],
        )

    async def getConfig(self, guildID):
        rows = await self._run("SELECT * FROM guildconfig WHERE guildID = ?", [guildID])
        return dict(rows[0]) if rows else {}


store = None


async def initDatabase():
    global store
    mongoUri = os.environ.get("MONGODB_URI")
    if mongoUri:
        store = MongoStore(mongoUri, os.environ.get("MONGODB_DB") or "gatekeeper")
        logger.info("Storing data in MongoDB")
    else:
        path = os.environ.get("DATABASE_PATH") or defaultSqlitePath
        store = SqliteStore(path)
        logger.info("MONGODB_URI is not set, storing data in SQLite at %s", path)
    await store.setup()


async def closeDatabase():
    global store
    if store is not None:
        await store.close()
        store = None


async def saveFlaggedMessage(message, attachment, termsFound, deleted, extractedText):
    loggeduuid = str(uuid.uuid4())
    normalizedText = extractedText.lower()
    document = {
        "uuid": loggeduuid,
        "messageID": str(message.id),
        "authorID": str(message.author.id),
        "authorName": str(message.author),
        "guildID": str(message.guild.id),
        "guildName": message.guild.name,
        "channelID": str(message.channel.id),
        "channelName": str(message.channel),
        "content": message.content,
        "extractedText": extractedText,
        "normalizedText": normalizedText,
        "collapsedText": normalizedText.replace(" ", ""),
        "termsFound": termsFound,
        "attachmentURL": attachment.url,
        "attachmentFilename": attachment.filename,
        "deleted": deleted,
        "timestamp": datetime.now(timezone.utc),
    }
    try:
        await store.insertFlagged(document)
        return loggeduuid
    except databaseErrors:
        logger.exception("Failed to save flagged message")
        return None


async def countTotalDetections():
    """Return the total, or None if it could not be read."""
    try:
        return await store.countAll()
    except databaseErrors:
        logger.exception("Failed to count total detections")
        return None


async def countUserDetections(authorID, guildID=None):
    """Count a user's detections, in one server or (without guildID) in all."""
    try:
        return await store.countByAuthor(
            str(authorID), None if guildID is None else str(guildID)
        )
    except databaseErrors:
        logger.exception("Failed to count detections for author %s", authorID)
        return 0


async def updateGuildConfig(guildID, values):
    try:
        await store.updateConfig(str(guildID), values)
        return True
    except databaseErrors:
        logger.exception("Failed to save settings for guild %s", guildID)
        return False


async def setDetectionChannel(guildID, channelID):
    return await updateGuildConfig(guildID, {"detectionChannelID": str(channelID)})


async def setGuildAction(guildID, action, threshold):
    return await updateGuildConfig(
        guildID, {"action": action, "actionThreshold": threshold}
    )


async def getGuildConfig(guildID):
    try:
        return await store.getConfig(str(guildID))
    except databaseErrors:
        logger.exception("Failed to read settings for guild %s", guildID)
        return {}
