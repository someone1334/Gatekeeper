import io
import json
import logging
import os

import discord
import pytesseract
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv
from PIL import Image

from database import (
    countTotalDetections,
    countUserDetections,
    countUserDetectionsInGuild,
    getDetectionChannel,
    getGuildAction,
    saveFlaggedMessage,
    setDetectionChannel,
    setGuildAction,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("scamdetect")

botToken = os.environ["DISCORD_BOT_TOKEN"]

bannedTermsPath = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "bannedterms.json"
)
with open(bannedTermsPath, encoding="utf-8") as bannedTermsFile:
    bannedTerms = json.load(bannedTermsFile)

intents = discord.Intents.default()
intents.message_content = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


@tree.command(
    name="setdetectionchannel",
    description="Set the channel where scam detection notices are posted.",
)
@app_commands.describe(channel="The channel to send detection notices to.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def setdetectionchannel(interaction, channel: discord.TextChannel):
    saved = await setDetectionChannel(interaction.guild_id, channel.id)
    if saved:
        await interaction.response.send_message(
            f"Detection notices will now be sent to {channel.mention}.", ephemeral=True
        )
    else:
        await interaction.response.send_message(
            "Failed to save the detection channel. Please try again.", ephemeral=True
        )


@tree.command(
    name="setaction",
    description="Set what happens when a user reaches a number of detections in this server.",
)
@app_commands.describe(
    action="What to do when the threshold is reached.",
    threshold="How many detections in this server before the action is applied.",
)
@app_commands.choices(
    action=[
        app_commands.Choice(name="Delete message only", value="delete"),
        app_commands.Choice(name="Kick user", value="kick"),
        app_commands.Choice(name="Ban user", value="ban"),
    ]
)
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def setaction(
    interaction, action: app_commands.Choice[str], threshold: app_commands.Range[int, 1]
):
    saved = await setGuildAction(interaction.guild_id, action.value, threshold)
    if saved:
        await interaction.response.send_message(
            f"Action set to **{action.name}** after **{threshold}** detection(s) in this server.",
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            "Failed to save the action. Please try again.", ephemeral=True
        )


@tree.error
async def on_app_command_error(interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message(
            "You need the Administrator permission to use this command.", ephemeral=True
        )
        return
    logger.exception("Unhandled application command error", exc_info=error)


def buildDeletedNotice(message, matchedTerm, serverDetections, globalDetections):
    view = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container(accent_colour=discord.Colour.red())
    container.add_item(discord.ui.TextDisplay("## Detection Alert"))
    container.add_item(discord.ui.Separator())
    container.add_item(
        discord.ui.TextDisplay(
            f"A message from {message.author.mention} was removed for "
            f"containing a banned term in an image attachment."
        )
    )
    container.add_item(discord.ui.Separator())
    container.add_item(
        discord.ui.TextDisplay(
            f"**Flagged keywords:** {', '.join(matchedTerm)}\n"
            f"**Channel:** {message.channel.mention}\n"
            f"**Detections in this server:** {serverDetections}\n"
            f"**Detections globally:** {globalDetections}"
        )
    )
    view.add_item(container)
    return view


def buildWarningDM(message):
    view = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container(accent_colour=discord.Colour.orange())
    container.add_item(discord.ui.TextDisplay("## Warning"))
    container.add_item(discord.ui.Separator())
    guildName = message.guild.name if message.guild else "the server"
    container.add_item(
        discord.ui.TextDisplay(
            f"Your message in **{guildName}** was removed because it was flagged as a scam. "
            f"Please do not post scam content here. Continued violations may result in a ban."
        )
    )
    view.add_item(container)
    return view


def matchBannedTerm(imageBytes):
    try:
        openedImage = Image.open(io.BytesIO(imageBytes))
        extractedText = pytesseract.image_to_string(openedImage)
    except Exception:
        logger.exception("Failed to run OCR on image attachment")
        return None
    normalizedText = extractedText.lower()
    collapsedText = normalizedText.replace(" ", "")
    termsFound = []
    for term in bannedTerms:
        if term in normalizedText or term.replace(" ", "") in collapsedText:
            termsFound.append(term)
    if len(termsFound) > 0:
        return {
            "found": True,
            "termsFound": termsFound,
            "extractedText": extractedText,
            "normalizedText": normalizedText,
            "collapsedText": collapsedText,
        }
    return None


@tasks.loop(minutes=1)
async def updateDetectionStatus():
    totalDetections = await countTotalDetections()
    activity = discord.Activity(
        type=discord.ActivityType.watching,
        name=f"{totalDetections} detections",
    )
    try:
        await client.change_presence(activity=activity)
    except discord.HTTPException:
        logger.exception("Failed to update bot presence")


@updateDetectionStatus.before_loop
async def beforeUpdateDetectionStatus():
    await client.wait_until_ready()


@client.event
async def on_ready():
    logger.info("Logged in as %s (id: %s)", client.user, client.user.id)
    logger.info("Loaded %d banned term(s)", len(bannedTerms))
    try:
        synced = await tree.sync()
        logger.info("Synced %d application command(s)", len(synced))
    except discord.HTTPException:
        logger.exception("Failed to sync application commands")
    if not updateDetectionStatus.is_running():
        updateDetectionStatus.start()


@client.event
async def on_message(message):
    if message.author == client.user:
        return
    if not message.attachments:
        return
    for attachment in message.attachments:
        contentType = attachment.content_type or ""
        if not contentType.startswith("image"):
            logger.debug(
                "Skipping non-image attachment %s (type: %s)",
                attachment.filename,
                contentType or "unknown",
            )
            continue
        logger.debug(
            "Scanning attachment %s from %s in #%s",
            attachment.filename,
            message.author,
            message.channel,
        )
        imageBytes = await attachment.read()
        matchedTerm = matchBannedTerm(imageBytes)
        if matchedTerm is None:
            continue
        logger.warning(
            "Banned term(s) %s detected in attachment %s from %s in #%s",
            matchedTerm["termsFound"],
            attachment.filename,
            message.author,
            message.channel,
        )
        priorDetections = await countUserDetections(message.author.id)
        guildPriorDetections = (
            await countUserDetectionsInGuild(message.author.id, message.guild.id)
            if message.guild
            else 0
        )
        serverDetections = guildPriorDetections + 1
        globalDetections = priorDetections + 1
        deleted = True
        try:
            await message.delete()
            logger.info(
                "Deleted message %s from %s in #%s",
                message.id,
                message.author,
                message.channel,
            )
        except discord.Forbidden:
            logger.error(
                "Missing permissions to delete message %s in #%s",
                message.id,
                message.channel,
            )
            deleted = False
        except discord.NotFound:
            logger.warning("Message %s already gone before deletion", message.id)
            deleted = False
        if deleted:
            targetChannel = message.channel
            if message.guild:
                configuredChannelID = await getDetectionChannel(message.guild.id)
                if configuredChannelID:
                    resolvedChannel = message.guild.get_channel(
                        int(configuredChannelID)
                    )
                    if resolvedChannel is not None:
                        targetChannel = resolvedChannel
                    else:
                        logger.warning(
                            "Configured detection channel %s not found in guild %s, falling back to #%s",
                            configuredChannelID,
                            message.guild.id,
                            message.channel,
                        )
            try:
                await targetChannel.send(
                    view=buildDeletedNotice(
                        message,
                        matchedTerm["termsFound"],
                        serverDetections,
                        globalDetections,
                    )
                )
            except discord.HTTPException:
                logger.exception("Failed to send deletion notice in #%s", targetChannel)
        try:
            await message.author.send(view=buildWarningDM(message))
            logger.info("Sent scam warning DM to %s", message.author)
        except discord.Forbidden:
            logger.warning(
                "Could not DM %s (DMs disabled or bot blocked)", message.author
            )
        except discord.HTTPException:
            logger.exception("Failed to send warning DM to %s", message.author)
        if message.guild:
            action, threshold = await getGuildAction(message.guild.id)
            if (
                action in ("kick", "ban")
                and threshold
                and serverDetections >= threshold
            ):
                reason = (
                    f"Scam detection threshold reached ({serverDetections} detections)"
                )
                try:
                    if action == "kick":
                        await message.guild.kick(message.author, reason=reason)
                        logger.info(
                            "Kicked %s from %s (%d detections)",
                            message.author,
                            message.guild,
                            serverDetections,
                        )
                    else:
                        await message.guild.ban(message.author, reason=reason)
                        logger.info(
                            "Banned %s from %s (%d detections)",
                            message.author,
                            message.guild,
                            serverDetections,
                        )
                except discord.Forbidden:
                    logger.error(
                        "Missing permissions to %s %s in %s",
                        action,
                        message.author,
                        message.guild,
                    )
                except discord.HTTPException:
                    logger.exception(
                        "Failed to %s %s in %s", action, message.author, message.guild
                    )
        loggeduuid = await saveFlaggedMessage(
            message,
            attachment,
            matchedTerm,
            deleted,
            matchedTerm["extractedText"],
            matchedTerm["normalizedText"],
            matchedTerm["collapsedText"],
        )
        if loggeduuid:
            logger.info("Logged flagged message %s to MongoDB", loggeduuid)
        break


client.run(botToken, log_handler=None)
