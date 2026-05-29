import logging
import os
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

load_dotenv()

logger = logging.getLogger("gatekeeper.database")

mongoUri = os.environ["MONGODB_URI"]
mongoDbName = os.environ["MONGODB_DB"]

mongoClient = AsyncMongoClient(mongoUri)
flaggedCollection = mongoClient[mongoDbName]["flaggedmessages"]
guildConfigCollection = mongoClient[mongoDbName]["guildconfig"]


async def saveFlaggedMessage(
    message,
    attachment,
    matchedTerm,
    deleted,
    extractedText,
    normalizedText,
    collapsedText,
):
    loggeduuid = str(uuid.uuid4())
    document = {
        "uuid": loggeduuid,
        "messageID": str(message.id),
        "authorID": str(message.author.id),
        "authorName": str(message.author),
        "guildID": str(message.guild.id) if message.guild else None,
        "guildName": message.guild.name if message.guild else None,
        "channelID": str(message.channel.id),
        "channelName": str(message.channel),
        "content": message.content,
        "extractedText": extractedText,
        "normalizedText": normalizedText,
        "collapsedText": collapsedText,
        "termsFound": matchedTerm["termsFound"],
        "attachmentURL": attachment.url,
        "attachmentFilename": attachment.filename,
        "deleted": deleted,
        "timestamp": datetime.now(timezone.utc),
    }
    try:
        await flaggedCollection.insert_one(document)
        logger.debug("Inserted flagged message %s into MongoDB", loggeduuid)
        return loggeduuid
    except PyMongoError:
        logger.exception("Failed to log flagged message to MongoDB")
        return None


async def countUserDetections(authorID):
    try:
        return await flaggedCollection.count_documents({"authorID": str(authorID)})
    except PyMongoError:
        logger.exception("Failed to count prior detections for author %s", authorID)
        return 0


async def countTotalDetections():
    try:
        return await flaggedCollection.count_documents({})
    except PyMongoError:
        logger.exception("Failed to count total detections")
        return 0


async def countUserDetectionsInGuild(authorID, guildID):
    try:
        return await flaggedCollection.count_documents(
            {"authorID": str(authorID), "guildID": guildID}
        )
    except PyMongoError:
        logger.exception(
            "Failed to count prior detections for author %s in guild %s",
            authorID,
            guildID,
        )
        return 0


async def setDetectionChannel(guildID, channelID):
    try:
        await guildConfigCollection.update_one(
            {"guildID": str(guildID)},
            {"$set": {"guildID": str(guildID), "detectionChannelID": str(channelID)}},
            upsert=True,
        )
        return True
    except PyMongoError:
        logger.exception("Failed to set detection channel for guild %s", guildID)
        return False


async def getDetectionChannel(guildID):
    try:
        document = await guildConfigCollection.find_one({"guildID": str(guildID)})
    except PyMongoError:
        logger.exception("Failed to read detection channel for guild %s", guildID)
        return None
    if document:
        return document.get("detectionChannelID")
    return None


async def setGuildAction(guildID, action, threshold):
    try:
        await guildConfigCollection.update_one(
            {"guildID": str(guildID)},
            {
                "$set": {
                    "guildID": str(guildID),
                    "action": action,
                    "actionThreshold": threshold,
                }
            },
            upsert=True,
        )
        return True
    except PyMongoError:
        logger.exception("Failed to set action for guild %s", guildID)
        return False


async def getGuildAction(guildID):
    try:
        document = await guildConfigCollection.find_one({"guildID": str(guildID)})
    except PyMongoError:
        logger.exception("Failed to read action for guild %s", guildID)
        return None, None
    if document:
        return document.get("action"), document.get("actionThreshold")
    return None, None
