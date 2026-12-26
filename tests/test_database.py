import asyncio
import os
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest import mock

import database


def fakeMessage(authorID=1, guildID=10):
    return SimpleNamespace(
        id=99,
        author=SimpleNamespace(id=authorID),
        guild=SimpleNamespace(id=guildID, name="Guild"),
        channel=SimpleNamespace(id=5),
        content="hello",
    )


attachment = SimpleNamespace(url="https://example.com/a.png", filename="a.png")


class StoreTests:
    async def asyncTearDown(self):
        await database.closeDatabase()

    async def save(self, **ids):
        return await database.saveFlaggedMessage(
            fakeMessage(**ids), attachment, ["bank"], True, "Bank"
        )

    async def testCounts(self):
        self.assertEqual(await database.countTotalDetections(), 0)
        results = await asyncio.gather(
            self.save(), self.save(), self.save(guildID=20), self.save(authorID=2)
        )
        self.assertTrue(all(results))
        self.assertEqual(await database.countTotalDetections(), 4)
        self.assertEqual(await database.countUserDetections(1), 3)
        self.assertEqual(await database.countUserDetections(1, 10), 2)

    async def testSettingsDoNotOverwriteEachOther(self):
        self.assertEqual(await database.getGuildConfig(10), {})
        self.assertTrue(await database.setDetectionChannel(10, 123))
        self.assertTrue(await database.setGuildAction(10, "kick", 2))
        self.assertTrue(await database.setGuildAction(10, "ban", 3))
        config = await database.getGuildConfig(10)
        self.assertEqual(config["detectionChannelID"], "123")
        self.assertEqual((config["action"], config["actionThreshold"]), ("ban", 3))


class SqliteTests(StoreTests, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = os.path.join(directory.name, "new", "test.db")
        self.environment = {"MONGODB_URI": "", "DATABASE_PATH": path}
        with mock.patch.dict(os.environ, self.environment):
            await database.initDatabase()

    async def testDataSurvivesRestart(self):
        await self.save()
        await database.closeDatabase()
        with mock.patch.dict(os.environ, self.environment):
            await database.initDatabase()
        self.assertEqual(await database.countTotalDetections(), 1)


@unittest.skipUnless(os.environ.get("TEST_MONGODB_URI"), "TEST_MONGODB_URI is not set")
class MongoTests(StoreTests, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.name = f"gatekeeper_test_{uuid.uuid4().hex}"
        environment = {
            "MONGODB_URI": os.environ["TEST_MONGODB_URI"],
            "MONGODB_DB": self.name,
        }
        with mock.patch.dict(os.environ, environment):
            await database.initDatabase()

    async def asyncTearDown(self):
        await database.store.client.drop_database(self.name)
        await super().asyncTearDown()
