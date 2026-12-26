import io
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import discord
from PIL import Image, ImageDraw, ImageFont

import database
import main


def fakeAttachment(contentType="image/png", data=b"", size=1):
    return SimpleNamespace(
        content_type=contentType,
        size=size,
        filename="a.png",
        url="https://example.com/a.png",
        read=AsyncMock(return_value=data),
    )


def fakeMessage(attachments=(), snapshots=(), bot=False):
    author = MagicMock(id=1, bot=bot, mention="<@1>", send=AsyncMock())
    guild = MagicMock(id=10, kick=AsyncMock(), ban=AsyncMock())
    guild.name = "Guild"
    return SimpleNamespace(
        id=99,
        author=author,
        guild=guild,
        channel=MagicMock(id=5, mention="<#5>", send=AsyncMock()),
        content="",
        attachments=list(attachments),
        message_snapshots=list(snapshots),
        delete=AsyncMock(),
    )


def httpError(kind, status):
    return kind(MagicMock(status=status, reason="error"), "error")


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = {
            "MONGODB_URI": "",
            "DATABASE_PATH": os.path.join(directory.name, "test.db"),
        }
        with mock.patch.dict(os.environ, environment):
            await database.initDatabase()
        self.addAsyncCleanup(database.closeDatabase)
        patcher = mock.patch.object(main, "extractText", return_value="mrbeast")
        self.extractText = patcher.start()
        self.addCleanup(patcher.stop)

    async def testScamIsDeletedAndReported(self):
        message = fakeMessage([fakeAttachment()])
        await main.on_message(message)
        message.delete.assert_awaited_once()
        message.channel.send.assert_awaited_once()
        message.author.send.assert_awaited_once()
        message.guild.ban.assert_not_awaited()
        self.assertEqual(await database.countTotalDetections(), 1)

    async def testCleanImageIsLeftAlone(self):
        self.extractText.return_value = "bank address"
        message = fakeMessage([fakeAttachment()])
        await main.on_message(message)
        message.delete.assert_not_awaited()

    async def testForwardedImageIsScanned(self):
        snapshot = SimpleNamespace(attachments=[fakeAttachment()])
        message = fakeMessage(snapshots=[snapshot])
        await main.on_message(message)
        message.delete.assert_awaited_once()

    async def testBotsDMsAndOtherFilesAreIgnored(self):
        directMessage = fakeMessage([fakeAttachment()])
        directMessage.guild = None
        for message in (
            fakeMessage([fakeAttachment()], bot=True),
            directMessage,
            fakeMessage([fakeAttachment("video/mp4"), fakeAttachment(None)]),
            fakeMessage([fakeAttachment(size=main.maxAttachmentBytes + 1)]),
        ):
            await main.on_message(message)
            message.delete.assert_not_awaited()

    async def testFailedDownloadDoesNotStopTheNextImage(self):
        broken = fakeAttachment()
        broken.read.side_effect = httpError(discord.NotFound, 404)
        message = fakeMessage([broken, fakeAttachment()])
        with self.assertLogs("gatekeeper", "ERROR"):
            await main.on_message(message)
        message.delete.assert_awaited_once()

    async def testNoRemovalClaimsWhenDeletionFails(self):
        message = fakeMessage([fakeAttachment()])
        message.delete.side_effect = httpError(discord.Forbidden, 403)
        with self.assertLogs("gatekeeper", "ERROR"):
            await main.on_message(message)
        message.channel.send.assert_not_awaited()
        message.author.send.assert_not_awaited()
        self.assertEqual(await database.countTotalDetections(), 1)

    async def testActionRunsAtThreshold(self):
        await database.setGuildAction(10, "ban", 2)
        first, second = fakeMessage([fakeAttachment()]), fakeMessage([fakeAttachment()])
        await main.on_message(first)
        first.guild.ban.assert_not_awaited()
        await main.on_message(second)
        second.guild.ban.assert_awaited_once()

    async def testNoticeGoesToConfiguredChannel(self):
        await database.setDetectionChannel(10, 123)
        message = fakeMessage([fakeAttachment()])
        configured = MagicMock(send=AsyncMock())
        message.guild.get_channel.return_value = configured
        await main.on_message(message)
        message.guild.get_channel.assert_called_once_with(123)
        configured.send.assert_awaited_once()
        message.channel.send.assert_not_awaited()


class ExtractTextTests(unittest.TestCase):
    def png(self, image):
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        return buffer.getvalue()

    @unittest.skipUnless(shutil.which("tesseract"), "tesseract is not installed")
    def testReadsText(self):
        image = Image.new("RGB", (900, 160), "white")
        font = ImageFont.load_default(size=48)
        ImageDraw.Draw(image).text((20, 40), "MrBeast casino bonus", "black", font)
        text = main.extractText(self.png(image))
        self.assertIn("mr beast", main.termMatcher.findTerms(text))

    def testHugeImagesAreRefused(self):
        image = Image.new("1", (10_000, 5_001))
        with self.assertRaises(ValueError):
            main.extractText(self.png(image))
