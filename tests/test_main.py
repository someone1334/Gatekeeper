import io
import os
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import AsyncMock, MagicMock

import discord
from PIL import Image, ImageDraw, ImageFont

import database
import main

rustReaderBuilt = os.path.isfile(main.rustReaderPath)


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
        with mock.patch.dict(os.environ, {"MONGODB_URI": ""}):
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


class TestCommandTests(unittest.IsolatedAsyncioTestCase):
    async def runCommand(self, attachment, text=""):
        interaction = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        with mock.patch.object(main, "extractText", return_value=text):
            await main.testdetection.callback(interaction, attachment)
        interaction.followup.send.assert_awaited_once()
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
        return interaction.followup.send.await_args.args[0]

    async def testFlaggedImage(self):
        reply = await self.runCommand(fakeAttachment(), "MrBeast casino")
        self.assertIn("**would be flagged**", reply)
        self.assertIn("mr beast", reply)

    async def testNearMissShowsWeakTerms(self):
        reply = await self.runCommand(fakeAttachment(), "bank address")
        self.assertIn("**would not be flagged**", reply)
        self.assertIn("2 of 4 needed", reply)

    async def testLongTextFitsInOneMessage(self):
        everyTerm = " ".join([*main.termMatcher.strong, *main.termMatcher.weak])
        reply = await self.runCommand(fakeAttachment(), everyTerm + "```" * 2000)
        self.assertLessEqual(len(reply), 2000)
        self.assertEqual(reply.count("```"), 2)

    async def testUnusableFilesAreExplained(self):
        self.assertIn(
            "attach an image", await self.runCommand(fakeAttachment("video/mp4"))
        )
        tooLarge = fakeAttachment(size=main.maxAttachmentBytes + 1)
        self.assertIn("could not be scanned", await self.runCommand(tooLarge))


class ExtractTextTests(unittest.TestCase):
    def png(self, image):
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        return buffer.getvalue()

    def useEngine(self, engine):
        patcher = mock.patch.object(main, "ocrEngine", engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def checkReadsText(self):
        image = Image.new("RGB", (900, 160), "white")
        font = ImageFont.load_default(size=48)
        ImageDraw.Draw(image).text((20, 40), "MrBeast casino bonus", "black", font)
        text = main.extractText(self.png(image))
        self.assertIn("mr beast", main.termMatcher.check(text).strong)

    @unittest.skipUnless(shutil.which("tesseract"), "tesseract is not installed")
    def testTesseractReadsText(self):
        self.useEngine("tesseract")
        self.checkReadsText()

    @unittest.skipUnless(rustReaderBuilt, "the Rust reader is not built")
    def testRustReadsText(self):
        self.useEngine("rust")
        with mock.patch.object(main.pytesseract, "image_to_string") as tesseract:
            self.checkReadsText()
        tesseract.assert_not_called()

    def testTesseractRefusesHugeImages(self):
        self.useEngine("tesseract")
        image = Image.new("1", (10_000, 5_001))
        with self.assertRaisesRegex(ValueError, "too large"):
            main.extractText(self.png(image))

    @unittest.skipUnless(rustReaderBuilt, "the Rust reader is not built")
    def testRustRefusesUnusableImages(self):
        self.useEngine("rust")
        image = Image.new("1", (10_000, 5_001))
        with self.assertRaisesRegex(ValueError, "too large"):
            main.extractText(self.png(image))
        with self.assertRaisesRegex(ValueError, "could not read the image"):
            main.extractText(b"not an image")

    def testBadEngineSettingsStopTheBot(self):
        self.useEngine("other")
        with self.assertRaisesRegex(SystemExit, "OCR_ENGINE must be"):
            main.checkOcrEngine()
        self.useEngine("rust")
        with (
            mock.patch.object(main, "rustReaderPath", "/missing/gatekeeper-read"),
            self.assertRaisesRegex(SystemExit, "isn't built"),
        ):
            main.checkOcrEngine()
