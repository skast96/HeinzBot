import datetime

import pytest

import heinz_bot
from modules import remind_me_bot
from tests.conftest import command_update, texts


class FakeDatabase:
    def __init__(self):
        self.jobs = {}

    def insert_into_remind_me_jobs(self, chat_id, message_id, user_id, username, specified_message, trigger_time):
        self.jobs[1] = {"id": 1, "chat_id": str(chat_id), "message_id": str(message_id), "user_id": user_id,
                        "username": username, "specified_message": specified_message,
                        "trigger_time": trigger_time.replace(tzinfo=None)}
        return 1

    def get_remind_me_job_by_id(self, job_id):
        return self.jobs[job_id]

    def get_remind_me_jobs(self):
        return list(self.jobs.values())

    def delete_remind_me_job_by_id(self, job_id):
        del self.jobs[job_id]


@pytest.fixture
def database(monkeypatch):
    fake = FakeDatabase()
    monkeypatch.setattr(remind_me_bot.Database, "instance", lambda: fake)
    return fake


@pytest.fixture
async def app(telegram, database):
    application = heinz_bot.build_application("1:test")
    await application.initialize()
    yield application
    await application.shutdown()


def reminder_jobs(app):
    return [job for job in app.job_queue.jobs() if job.callback is remind_me_bot.remind_me_callback]


async def test_reminder_is_stored_in_vienna_time_and_scheduled(app, telegram, database):
    await app.process_update(command_update(app.bot, "/remindme 2h Kaffee *holen_"))
    expected = datetime.datetime.now(remind_me_bot.VIENNA) + datetime.timedelta(hours=2)
    stored = database.jobs[1]["trigger_time"].replace(tzinfo=remind_me_bot.VIENNA)
    assert abs(stored - expected) < datetime.timedelta(seconds=5)
    assert len(reminder_jobs(app)) == 1
    assert "Passt, bitte oida" in texts(telegram)[-1]

    # special characters would otherwise break the Markdown and the reminder would never arrive
    await reminder_jobs(app)[0].run(app)
    assert "Kaffee \\*holen\\_" in texts(telegram)[-1]
    assert database.jobs == {}


async def test_past_time_is_refused(app, telegram, database):
    await app.process_update(command_update(app.bot, "/remindme 01.12.2021 zu spät"))
    assert "scho vorbei" in texts(telegram)[-1]
    assert database.jobs == {}


async def test_missed_reminders_are_sent_after_a_restart(app, telegram, database):
    past = datetime.datetime(2026, 1, 1, 12, 0)
    database.jobs[1] = {"id": 1, "chat_id": "5", "message_id": "10", "user_id": None, "username": None,
                        "specified_message": "Zahnarzt", "trigger_time": past}
    await remind_me_bot.schedule_remind_me_jobs_from_db(app.job_queue)
    job = reminder_jobs(app)[0]
    assert job.job.trigger.run_date > datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=5)
    await job.run(app)
    assert "Zahnarzt" in texts(telegram)[-1]
    assert database.jobs == {}
