import asyncio
import io
import logging
import os
import subprocess
import sys

import discord
import pytesseract
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv
from PIL import Image

from database import (
    closeDatabase,
    countTotalDetections,
    countUserDetections,
    getGuildConfig,
    initDatabase,
    saveFlaggedMessage,
    setDetectionChannel,
    setGuildAction,
)
from matcher import TermMatcher

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("gatekeeper")

bannedTermsPath = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "bannedterms.json"
)
termMatcher = TermMatcher.fromFile(bannedTermsPath)

maxAttachmentBytes = 25 * 1024 * 1024
maxImagePixels = 50_000_000
ocrTimeoutSeconds = 30
ocrEngine = os.environ.get("OCR_ENGINE", "").strip().lower() or "tesseract"
rustReaderPath = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "rust",
    "target",
    "release",
    "gatekeeper-read.exe" if os.name == "nt" else "gatekeeper-read",
)
maxPreviewLength = 1000
ocrSlots = asyncio.Semaphore(2)

intents = discord.Intents.default()
intents.message_content = True


class Gatekeeper(discord.Client):
    async def setup_hook(self):
        await initDatabase()
        logger.info("Loaded %d banned term(s)", len(termMatcher))
        try:
            synced = await tree.sync()
            logger.info("Synced %d application command(s)", len(synced))
        except discord.HTTPException:
            logger.exception("Failed to sync application commands")
        updateDetectionStatus.start()

    async def close(self):
        updateDetectionStatus.cancel()
        await super().close()
        await closeDatabase()


client = Gatekeeper(intents=intents)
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
    await interaction.response.defer(ephemeral=True)
    saved = await setDetectionChannel(interaction.guild_id, channel.id)
    if saved:
        await interaction.followup.send(
            f"Detection notices will now be sent to {channel.mention}.", ephemeral=True
        )
    else:
        await interaction.followup.send(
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
    await interaction.response.defer(ephemeral=True)
    saved = await setGuildAction(interaction.guild_id, action.value, threshold)
    if saved:
        await interaction.followup.send(
            f"Action set to **{action.name}** after **{threshold}** detection(s) in this server.",
            ephemeral=True,
        )
    else:
        await interaction.followup.send(
            "Failed to save the action. Please try again.", ephemeral=True
        )


@tree.command(
    name="testdetection",
    description="Check whether an image would be flagged, without taking any action.",
)
@app_commands.describe(image="The image to test.")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.checks.has_permissions(administrator=True)
async def testdetection(interaction, image: discord.Attachment):
    await interaction.response.defer(ephemeral=True)
    if not isImage(image):
        await interaction.followup.send("Please attach an image.", ephemeral=True)
        return
    extractedText = await readAttachmentText(image)
    if extractedText is None:
        await interaction.followup.send(
            "That image could not be scanned. It may be too large or damaged.",
            ephemeral=True,
        )
        return
    await interaction.followup.send(
        buildTestReport(termMatcher.check(extractedText), extractedText),
        ephemeral=True,
    )


@tree.error
async def on_app_command_error(interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        text = "You need the Administrator permission to use this command."
    else:
        logger.error("Unhandled application command error", exc_info=error)
        text = "Something went wrong. Please try again."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except discord.HTTPException:
        logger.exception("Failed to report a command error to the user")


def buildTestReport(result, extractedText):
    verdict = "would be flagged" if result.flagged else "would not be flagged"
    preview = extractedText.strip().replace("`", "'")[:maxPreviewLength]
    return (
        f"This image **{verdict}**.\n"
        f"**Strong terms:** {', '.join(result.strong) or 'none'}\n"
        f"**Weak terms:** {', '.join(result.weak) or 'none'} "
        f"({len(result.weak)} of {termMatcher.weakThreshold} needed)\n"
        f"**Action phrases:** {', '.join(result.action) or 'none'}\n"
        f"**Text found:**\n```\n{preview or 'none'}\n```"
    )


def buildDeletedNotice(message, termsFound, serverDetections, globalDetections):
    view = discord.ui.LayoutView(timeout=None)
    container = discord.ui.Container(accent_colour=discord.Colour.red())
    container.add_item(discord.ui.TextDisplay("## Detection Alert"))
    container.add_item(discord.ui.Separator())
    container.add_item(
        discord.ui.TextDisplay(
            f"A message from {message.author.mention} was removed for "
            f"containing scam terms in an image attachment."
        )
    )
    container.add_item(discord.ui.Separator())
    container.add_item(
        discord.ui.TextDisplay(
            f"**Flagged keywords:** {', '.join(termsFound)}\n"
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
    container.add_item(
        discord.ui.TextDisplay(
            f"Your message in **{message.guild.name}** was removed because it was flagged as a scam. "
            f"Please do not post scam content here. Continued violations may result in a ban."
        )
    )
    view.add_item(container)
    return view


def isImage(attachment):
    return (attachment.content_type or "").startswith("image/")


def extractText(imageBytes):
    if ocrEngine == "rust":
        return extractTextWithRust(imageBytes)
    return extractTextWithTesseract(imageBytes)


def extractTextWithRust(imageBytes):
    finished = subprocess.run(
        [rustReaderPath],
        input=imageBytes,
        capture_output=True,
        timeout=ocrTimeoutSeconds,
    )
    if finished.returncode != 0:
        details = finished.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"the Rust reader failed: {details or finished.returncode}")
    return finished.stdout.decode("utf-8")


def extractTextWithTesseract(imageBytes):
    with Image.open(io.BytesIO(imageBytes)) as openedImage:
        width, height = openedImage.size
        if width * height > maxImagePixels:
            raise ValueError(f"image is too large to scan ({width}x{height})")
        return pytesseract.image_to_string(openedImage, timeout=ocrTimeoutSeconds)


async def readAttachmentText(attachment):
    if attachment.size > maxAttachmentBytes:
        logger.warning(
            "Skipping %s: %d bytes is too large to scan",
            attachment.filename,
            attachment.size,
        )
        return None
    try:
        async with ocrSlots:
            imageBytes = await attachment.read()
            return await asyncio.to_thread(extractText, imageBytes)
    except Exception:
        logger.exception("Failed to scan image attachment %s", attachment.filename)
        return None


@tasks.loop(minutes=1)
async def updateDetectionStatus():
    totalDetections = await countTotalDetections()
    if totalDetections is None:
        return
    activity = discord.Activity(
        type=discord.ActivityType.watching,
        name=f"{totalDetections} detections",
    )
    await client.change_presence(activity=activity)


@updateDetectionStatus.before_loop
async def beforeUpdateDetectionStatus():
    await client.wait_until_ready()


@client.event
async def on_ready():
    logger.info("Logged in as %s (id: %s)", client.user, client.user.id)


@client.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return
    attachments = list(message.attachments)
    for snapshot in message.message_snapshots:
        attachments.extend(snapshot.attachments)
    for attachment in attachments:
        if not isImage(attachment):
            continue
        extractedText = await readAttachmentText(attachment)
        if extractedText is None:
            continue
        result = termMatcher.check(extractedText)
        if result.flagged:
            await handleDetection(message, attachment, result.terms, extractedText)
            break


async def handleDetection(message, attachment, termsFound, extractedText):
    logger.warning(
        "Banned term(s) %s detected in attachment %s from %s in #%s",
        termsFound,
        attachment.filename,
        message.author,
        message.channel,
    )
    deleted = await deleteMessage(message)
    await saveFlaggedMessage(message, attachment, termsFound, deleted, extractedText)
    serverDetections = max(
        1, await countUserDetections(message.author.id, message.guild.id)
    )
    globalDetections = max(
        serverDetections, await countUserDetections(message.author.id)
    )
    config = await getGuildConfig(message.guild.id)
    if deleted:
        await sendNotice(
            message, config, termsFound, serverDetections, globalDetections
        )
        await sendWarning(message)
    await applyAction(message, config, serverDetections)


async def deleteMessage(message):
    try:
        await message.delete()
    except discord.NotFound:
        logger.warning("Message %s already gone before deletion", message.id)
        return False
    except discord.HTTPException:
        logger.exception(
            "Failed to delete message %s in #%s", message.id, message.channel
        )
        return False
    logger.info(
        "Deleted message %s from %s in #%s",
        message.id,
        message.author,
        message.channel,
    )
    return True


async def sendNotice(message, config, termsFound, serverDetections, globalDetections):
    targetChannel = message.channel
    configuredChannelID = config.get("detectionChannelID")
    if configuredChannelID:
        resolvedChannel = message.guild.get_channel(int(configuredChannelID))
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
                message, termsFound, serverDetections, globalDetections
            )
        )
    except discord.HTTPException:
        logger.exception("Failed to send deletion notice in #%s", targetChannel)


async def sendWarning(message):
    try:
        await message.author.send(view=buildWarningDM(message))
        logger.info("Sent scam warning DM to %s", message.author)
    except discord.Forbidden:
        logger.warning("Could not DM %s (DMs disabled or bot blocked)", message.author)
    except discord.HTTPException:
        logger.exception("Failed to send warning DM to %s", message.author)


async def applyAction(message, config, serverDetections):
    action = config.get("action")
    threshold = config.get("actionThreshold")
    if action not in ("kick", "ban") or not threshold or serverDetections < threshold:
        return
    reason = f"Scam detection threshold reached ({serverDetections} detections)"
    try:
        if action == "kick":
            await message.guild.kick(message.author, reason=reason)
        else:
            await message.guild.ban(message.author, reason=reason)
    except discord.HTTPException:
        logger.exception("Failed to %s %s in %s", action, message.author, message.guild)
        return
    logger.info(
        "Applied %s to %s in %s (%d detections)",
        action,
        message.author,
        message.guild,
        serverDetections,
    )


def checkOcrEngine():
    if ocrEngine not in ("tesseract", "rust"):
        sys.exit(f"OCR_ENGINE must be tesseract or rust, not {ocrEngine!r}.")
    if ocrEngine == "rust" and not os.path.isfile(rustReaderPath):
        sys.exit(
            "OCR_ENGINE is rust, but the reader isn't built. Run: "
            "cargo build --release --manifest-path rust/Cargo.toml"
        )
    logger.info("Reading images with the %s engine", ocrEngine)


def main():
    botToken = os.environ.get("DISCORD_BOT_TOKEN")
    if not botToken:
        sys.exit("DISCORD_BOT_TOKEN is not set. See .env.example.")
    checkOcrEngine()
    client.run(botToken, log_handler=None)


if __name__ == "__main__":
    main()
