import logging
import os
import uuid
from collections import Counter
from datetime import datetime, timezone

from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

logger = logging.getLogger("gatekeeper.database")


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


class MemoryStore:
    def __init__(self):
        self.detections = Counter()
        self.guildConfig = {}

    async def setup(self):
        pass

    async def close(self):
        pass

    async def insertFlagged(self, document):
        self.detections[document["authorID"], document["guildID"]] += 1

    async def countAll(self):
        return self.detections.total()

    async def countByAuthor(self, authorID, guildID=None):
        if guildID is not None:
            return self.detections[authorID, guildID]
        return sum(
            count
            for (detectedAuthorID, _), count in self.detections.items()
            if detectedAuthorID == authorID
        )

    async def updateConfig(self, guildID, values):
        self.guildConfig.setdefault(guildID, {}).update(values)

    async def getConfig(self, guildID):
        return dict(self.guildConfig.get(guildID, {}))


store = None


async def initDatabase():
    global store
    mongoUri = os.environ.get("MONGODB_URI")
    if mongoUri:
        store = MongoStore(mongoUri, os.environ.get("MONGODB_DB") or "gatekeeper")
        logger.info("Storing data in MongoDB")
    else:
        store = MemoryStore()
        logger.warning(
            "MONGODB_URI is not set, so settings and counts reset on restart"
        )
    await store.setup()


async def closeDatabase():
    global store
    if store is not None:
        await store.close()
        store = None


async def saveFlaggedMessage(message, attachment, termsFound, deleted, extractedText):
    normalizedText = extractedText.lower()
    document = {
        "uuid": str(uuid.uuid4()),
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
    except PyMongoError:
        logger.exception("Failed to save flagged message")


async def countTotalDetections():
    try:
        return await store.countAll()
    except PyMongoError:
        logger.exception("Failed to count total detections")
        return None


async def countUserDetections(authorID, guildID=None):
    try:
        return await store.countByAuthor(
            str(authorID), None if guildID is None else str(guildID)
        )
    except PyMongoError:
        logger.exception("Failed to count detections for author %s", authorID)
        return 0


async def updateGuildConfig(guildID, values):
    try:
        await store.updateConfig(str(guildID), values)
        return True
    except PyMongoError:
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
    except PyMongoError:
        logger.exception("Failed to read settings for guild %s", guildID)
        return {}
